import json
import os
import jwt
import requests
from jwt import PyJWKClient
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from neo4j import GraphDatabase
from pydantic import BaseModel
from typing import Optional, List

# Configuration
KEYCLOAK_URL = os.getenv("KEYCLOAK_REALM_URL", "http://localhost:8080/realms/workbench")
NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "password")
# The fleet's identity claim. Users (and so draft ownership) are keyed on it, never on `sub`:
# a brokered and a local login of one person have different `sub` values.
AUTHZ_CLAIM = os.getenv("AUTHZ_CLAIM", "authz_id")


def token_audience() -> str:
    """The client every accepted token must name in `aud` (architect, b5): the workbench's own."""
    return os.getenv("KEYCLOAK_AUDIENCE", "training-workbench")


def token_issuer() -> str:
    """The realm's issuer as tokens carry it: the public realm URL, which differs from the
    in-cluster KEYCLOAK_REALM_URL the keys are fetched from."""
    return os.getenv("KEYCLOAK_ISSUER") or KEYCLOAK_URL


def store_writes_on() -> bool:
    """The api holds the shared Neo4j admin credential; every write to the shared graph waits on WB_STORE_WRITES=on."""
    return os.getenv("WB_STORE_WRITES", "").strip().lower() == "on"


def deck_template_ui_on() -> bool:
    """The deck template settings screen and its routes wait on WB_DECK_TEMPLATE_UI=on; exports never read it."""
    return os.getenv("WB_DECK_TEMPLATE_UI", "").strip().lower() == "on"

def alignment_review_ui_on() -> bool:
    """The Review entry in the top bar waits on WB_ALIGNMENT_REVIEW_UI=on; the proposal routes never read it."""
    return os.getenv("WB_ALIGNMENT_REVIEW_UI", "").strip().lower() == "on"

def extraction_review_ui_on() -> bool:
    """The Extraction review entry waits on WB_EXTRACTION_REVIEW_UI=on; the routes answer 404 without it."""
    return os.getenv("WB_EXTRACTION_REVIEW_UI", "").strip().lower() == "on"


def extraction_review_writes_on() -> bool:
    """Recording an extraction review verdict waits on WB_EXTRACTION_REVIEW_WRITES=on (architect, 2026-12-19): its own switch,
    off by default, independent of WB_STORE_WRITES, which holds the workbench's writes to the shared graph."""
    return os.getenv("WB_EXTRACTION_REVIEW_WRITES", "").strip().lower() == "on"

# OAuth2 Scheme
oauth2_scheme = OAuth2PasswordBearer(tokenUrl=f"{KEYCLOAK_URL}/protocol/openid-connect/token")
# The same bearer, None when absent: for routes whose need for a token depends on the deploy
optional_bearer = OAuth2PasswordBearer(tokenUrl=f"{KEYCLOAK_URL}/protocol/openid-connect/token", auto_error=False)

class User(BaseModel):
    id: str
    email: Optional[str] = None
    roles: List[str] = []

def user_from_claims(payload: dict) -> User:
    """The User a verified token names: id is the AUTHZ_CLAIM claim, with no fallback to `sub`."""
    user_id = payload.get(AUTHZ_CLAIM)
    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Token carries no {AUTHZ_CLAIM} claim",
            headers={"WWW-Authenticate": "Bearer"},
        )
    roles = (payload.get("realm_access") or {}).get("roles", [])
    return User(id=user_id, email=payload.get("email"), roles=roles)

def get_db_driver():
    return GraphDatabase.driver(NEO4J_URI, auth=(NEO4J_USER, NEO4J_PASSWORD), liveness_check_timeout=60)

def get_current_user(token: str = Depends(oauth2_scheme)) -> User:
    try:
        # 1. Validate Token via JWKS
        jwks_url = f"{KEYCLOAK_URL}/protocol/openid-connect/certs"
        jwks_client = PyJWKClient(jwks_url)
        print(f"DEBUG: Validating token against JWKS: {jwks_url}")
        
        signing_key = jwks_client.get_signing_key_from_jwt(token)
        
        # DEBUG: Print token headers
        unverified_header = jwt.get_unverified_header(token)
        print(f"DEBUG: Token Header: {unverified_header}")

        payload = jwt.decode(
            token,
            signing_key.key,
            algorithms=["RS256"],
            audience=token_audience(),
            issuer=token_issuer(),
            options={"require": ["exp", "iss", "aud"]},
        )
        user = user_from_claims(payload)
        print(f"DEBUG: Token decoded successfully. User: {user.id}")

        # 2. Sync User to Neo4j (a graph write, so held with the others)
        if store_writes_on():
            sync_user_to_neo4j(user)
        
        return user
        
    except HTTPException:
        raise
    except jwt.ExpiredSignatureError:
        print("DEBUG: Token Expired")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except (jwt.InvalidAudienceError, jwt.InvalidIssuerError, jwt.MissingRequiredClaimError) as e:
        # Which client and realm minted it (claim values, not secrets), so a mismatch can be fixed.
        try:
            seen = jwt.decode(token, options={"verify_signature": False})
        except jwt.PyJWTError:
            seen = {}
        print(f"DEBUG: token refused ({e}): iss={seen.get('iss')!r} aud={seen.get('aud')!r} azp={seen.get('azp')!r}; "
              f"want iss={token_issuer()!r} aud={token_audience()!r}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Could not validate credentials: {e}",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.PyJWTError as e:
        print(f"DEBUG: PyJWT Validation Error: {e}")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Could not validate credentials: {e}",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except Exception as e:
        print(f"Auth Error (General): {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication failed",
            headers={"WWW-Authenticate": "Bearer"},
        )

def sync_user_to_neo4j(user: User):
    """
    Ensures the user exists in Neo4j.
    """
    driver = get_db_driver()
    try:
        with driver.session() as session:
            session.run(
                """
                MERGE (u:User {id: $id})
                SET u.email = $email,
                    u.last_login = datetime()
                """,
                id=user.id,
                email=user.email
            )
    except Exception as e:
        print(f"Failed to sync user to Neo4j: {e}")
    finally:
        driver.close()


class DeciderUnavailable(Exception):
    """Topaz gave no readable answer. That is not a no: the route answers 503, never 403."""


def _capability_granted(object_id: str, subject_id: str) -> bool:
    """Asks the fleet's one decider whether subject_id can invoke the capability object_id.

    The caller has already checked that TOPAZ_DIRECTORY_URL is set. subject_id must be the fleet's entitlement key:
    AUTHZ_CLAIM has to name the same claim as the fleet's USER_ENTITLEMENT_CLAIM, or a granted user reads as
    ungranted."""
    return _relation_granted("capability", object_id, "can_invoke", subject_id)


def _relation_granted(object_type: str, object_id: str, relation: str, subject_id: str) -> bool:
    """Asks the decider whether user subject_id holds relation on object_type:object_id. Same preconditions and
    answers as _capability_granted: 404 is ungranted, anything else unexpected raises DeciderUnavailable."""
    url = os.getenv("TOPAZ_DIRECTORY_URL", "").strip().rstrip("/")
    try:
        r = requests.post(
            f"{url}/api/v3/directory/check",
            json={"object_type": object_type, "object_id": object_id,
                  "relation": relation, "subject_type": "user", "subject_id": subject_id},
            timeout=5,
            allow_redirects=False,
        )
    except requests.RequestException as e:
        raise DeciderUnavailable(str(e)) from e
    if r.status_code == 404:  # object not found = ungranted
        return False
    if r.status_code != 200:
        raise DeciderUnavailable(f"HTTP {r.status_code}")
    try:
        body = r.json()
    except ValueError as e:
        raise DeciderUnavailable("body is not JSON") from e
    if not isinstance(body, dict):
        raise DeciderUnavailable("body is not an object")
    check = body.get("check", False)  # absent = no
    if not isinstance(check, bool):
        raise DeciderUnavailable("check is not a boolean")
    return check


def can_review(subject_id: str) -> bool:
    """Whether subject_id holds can_review:<ALIGNMENT_REVIEW_SUBJECT>. Unconfigured is a deny."""
    url = os.getenv("TOPAZ_DIRECTORY_URL", "").strip().rstrip("/")
    subject = os.getenv("ALIGNMENT_REVIEW_SUBJECT", "").strip()
    if not url or not subject or not subject_id:
        print("WARN: proposal review denied: TOPAZ_DIRECTORY_URL or ALIGNMENT_REVIEW_SUBJECT is not set")
        return False
    return _capability_granted(f"can_review:{subject}", subject_id)


def can_configure_templates(subject_id: str) -> bool:
    """Whether subject_id holds can_configure:deck_template. The setting changes every user's exports, so
    an unset TOPAZ_DIRECTORY_URL is a deny."""
    url = os.getenv("TOPAZ_DIRECTORY_URL", "").strip()
    if not url or not subject_id:
        print("WARN: deck template configuration denied: TOPAZ_DIRECTORY_URL is not set")
        return False
    return _capability_granted("can_configure:deck_template", subject_id)


def extraction_review_scopes() -> dict[str, dict]:
    """EXTRACTION_REVIEW_SCOPES: {"<scope>": {"object_type": "<type>", "object": "<directory object id>", "relation": "<relation>"}}.
    One relation per scope; the relation's name is the reviewer's role. A malformed value drops everything, a bad entry drops that
    entry; the WARN names no value."""
    raw = os.getenv("EXTRACTION_REVIEW_SCOPES", "").strip()
    if not raw:
        return {}
    try:
        parsed = json.loads(raw)
    except ValueError:
        parsed = None
    if not isinstance(parsed, dict):
        print("WARN: EXTRACTION_REVIEW_SCOPES is not a JSON object; no extraction review scopes")
        return {}
    out: dict[str, dict] = {}
    keys = ("object_type", "object", "relation")
    for scope, entry in parsed.items():
        vals = [entry.get(k) if isinstance(entry, dict) else None for k in keys]
        if isinstance(scope, str) and scope.strip() and all(isinstance(v, str) and v.strip() for v in vals):
            out[scope] = {k: v.strip() for k, v in zip(keys, vals)}
        else:
            print("WARN: an EXTRACTION_REVIEW_SCOPES entry needs a non-blank object_type, object and relation; entry dropped")
    return out


def review_scopes_for(subject_id: str) -> list[tuple[str, str]]:
    """(scope, role) for every configured scope where the directory grants subject_id the scope's relation on its object. The role is
    that relation's name, read from the directory on the server (architect, 2026-12-19), never from the caller. Unset directory or a
    blank subject is a deny. DeciderUnavailable propagates."""
    url = os.getenv("TOPAZ_DIRECTORY_URL", "").strip()
    if not url or not subject_id or not subject_id.strip():
        print("WARN: extraction review denied: TOPAZ_DIRECTORY_URL is not set or the user id is blank")
        return []
    return [(scope, e["relation"]) for scope, e in extraction_review_scopes().items()
            if _relation_granted(e["object_type"], e["object"], e["relation"], subject_id)]
