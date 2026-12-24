from dotenv import load_dotenv

# Load env vars first
load_dotenv()

from fastapi import FastAPI, HTTPException, Query, Body, Depends, File, Form, UploadFile
from fastapi.responses import FileResponse
from src.publishing import deck_template, template_config
from src.publishing.course import DeckExportError
from src.publishing.deck_export import load_mapping, mapping_warnings
from src.publishing import pagination
from src.publishing.render import FORMATS, output_filename, preview_pages, render_readiness
from src.publishing.image_ids import list_generated_objects
from src.publishing.render_jobs import create_job, job_file, read_job, run_job
from src.services import outline_jobs
from src.auth.security import get_current_user, optional_bearer, store_writes_on, deck_template_ui_on, alignment_review_ui_on, extraction_review_ui_on, extraction_review_writes_on, review_scopes_for, User, can_review, can_configure_templates, DeciderUnavailable
from fastapi.middleware.cors import CORSMiddleware
from typing import List, Dict, Any, Literal, Optional
from pydantic import BaseModel, Field, StrictInt
from src.workbench.slide_plans import joined_markdown, plans_view, stored_json, validate_plans
from src.publishing.pagination import SLIDE_TYPES
import os
import json
import asyncio
import time
from datetime import datetime, timedelta, timezone
from sse_starlette.sse import EventSourceResponse

from src.storage.neo4j import Neo4jClient
from src.storage.weaviate import WeaviateClient
from src.storage.minio import MinioClient
from src.workbench.models import (
    ConceptNode, SourceSlide, TargetDraftNode, UnplacedSlide, SynthesisRequest, SearchRequest,
    GenerateSkeletonRequest, GenerateSkeletonResponse, SkeletonRequest, ProjectTreeResponse,
    RenderRequest
)

from src.workbench.api_prefix import ApiPrefix
from src.workbench.source_reader import get_source_reader
from src.workbench import alignment, asset_links, section_concepts
from src.workbench.unplaced import (unplaced_for_tree, parse_suggestions, parse_resolved, restore_edge,
                                    dismissed_for_tree, merge_suggestions)
from src.workbench.source_routes import (
    get_alignment_store, _course_name, _port_source_tree, _port_source_filters, _port_course_slides,
    _port_course_sections, _port_slide_details, _port_embedded_images,
    _port_embedded_images_for_slides, _port_resolve_image_urls, _port_resolve_image_url,
    _port_search_concepts, _port_slides_by_concept, _port_heatmap, _port_search_source_tree,
    _course_tree,
)

BUCKET_NAME = os.getenv("BUCKET_NAME", "training-content")

app = FastAPI(title="Training Consolidation Workbench API")

# Allow CORS for local frontend development
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# The api answers every route both at the root and under /api; a shared-host ingress routes only /api to it.
app.add_middleware(ApiPrefix)



def fixture_mode() -> bool:
    return os.getenv("SOURCE_READER", "").strip().lower() == "fixture"


def require_platform_reader(token: Optional[str] = Depends(optional_bearer)) -> Optional[User]:
    """Live reads of platform data (decks, slides, concepts, pages) need a signed-in user of the realm
    (architect, b4). Fixture reads serve committed test data and stay open (local dev, route_diff)."""
    if fixture_mode():
        return None
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated", headers={"WWW-Authenticate": "Bearer"})
    return get_current_user(token)


@app.on_event("startup")
def _warm_deck_template():
    deck_template.warm()


@app.get("/healthz")
def healthz():
    """Liveness and readiness for the chart's probes; touches no store."""
    return {"status": "ok"}


# Initialize Clients
# In a real app, use dependency injection or lifespan events
class _LazyClient:
    """Builds the wrapped client on first attribute access (weaviate v3 connects in its constructor)."""
    def __init__(self, factory):
        object.__setattr__(self, '_factory', factory)
        object.__setattr__(self, '_inst', None)

    def __getattr__(self, name):
        inst = object.__getattribute__(self, '_inst')
        if inst is None:
            inst = object.__getattribute__(self, '_factory')()
            object.__setattr__(self, '_inst', inst)
        return getattr(inst, name)


neo4j_client = _LazyClient(Neo4jClient)
weaviate_client = _LazyClient(WeaviateClient)
minio_client = _LazyClient(MinioClient)

# --- A. The Explorer Module ---

@app.get("/source/tree", response_model=List[Dict[str, Any]], dependencies=[Depends(require_platform_reader)])
def get_source_tree(engineering_discipline: Optional[str] = None):
    """
    Returns the hierarchy of Business Units -> Courses.
    Optional: Filter by engineering discipline.
    """
    reader = get_source_reader()
    if reader is not None:
        return _port_source_tree(reader, engineering_discipline)
    discipline = engineering_discipline
    if discipline:
        # Convert discipline to title case to match DB values (e.g. "software" -> "Software")
        # Or handle via backend logic if DB is strict.
        # Assuming DB uses Capitalized "Software", "Mechanical" etc.
        query = """
        MATCH (c:Course)
        WHERE toLower(c.discipline) CONTAINS toLower($discipline)
        RETURN c.business_unit as bu, c.id as id, c.title as title, c.discipline as engineering_discipline,
               c.filename as filename, c.version as version
        ORDER BY bu, title
        """
        # Use simple parameter for CONTAINS check
        params = {"discipline": discipline}
    else:
        query = """
        MATCH (c:Course)
        RETURN c.business_unit as bu, c.id as id, c.title as title, c.discipline as engineering_discipline,
               c.filename as filename, c.version as version
        ORDER BY bu, title
        """
        params = {}
        
    results = neo4j_client.execute_query(query, params)

    # Same grouping as the port path: BU names folded, null BU under "Uncategorized"
    return _course_tree([
        {"id": row["id"], "title": row["title"], "business_unit": row.get("bu"),
         "discipline": row.get("engineering_discipline"),
         "filename": row.get("filename"), "version": row.get("version")}
        for row in results
    ])

@app.get("/source/course/{course_id}/slides", response_model=List[Dict[str, Any]], dependencies=[Depends(require_platform_reader)])
def get_course_slides(course_id: str):
    """
    Returns slides for a specific course.
    """
    reader = get_source_reader()
    if reader is not None:
        return _port_course_slides(reader, get_alignment_store(reader), course_id)
    # One query for every slide (same concept normalisation as /source/slide/{id}).
    query = """
    MATCH (c:Course {id: $course_id})-[:HAS_SLIDE]->(s:Slide)
    OPTIONAL MATCH (s)-[t:TEACHES]->(con:Concept)
    OPTIONAL MATCH (con)-[:ALIGNS_TO]->(cc:CanonicalConcept)
    WITH s, coalesce(cc.name, con.name) as display_name, max(t.salience) as salience
    WITH s, collect(DISTINCT {name: display_name, salience: salience}) as concepts
    RETURN s.id as id, s.number as number, s.text as text, s.elements as elements, concepts
    ORDER BY s.number
    """
    results = neo4j_client.execute_query(query, {"course_id": course_id})
    title_rows = neo4j_client.execute_query(
        "MATCH (c:Course {id: $course_id}) RETURN c.title as title, c.filename as filename", {"course_id": course_id})
    course_title = _course_name(title_rows[0]) if title_rows else None
    # One MinIO listing for the course instead of one per slide.
    pages = {}
    prefix = f"{course_id}/generated/"
    for obj in minio_client.list_objects(BUCKET_NAME, prefix=prefix, recursive=True):
        name = obj.object_name
        if "/pages/page_" in name and name.endswith(".png"):
            pages[name.rsplit("/pages/page_", 1)[1][:-4]] = name
    out = []
    for row in results:
        page_num = row["id"].rsplit("_p", 1)[-1]
        object_name = pages.get(page_num) or f"{course_id}/generated/pages/page_{page_num}.png"
        try:
            elements = json.loads(row["elements"]) if row.get("elements") else []
        except Exception:
            elements = []
        out.append({
            "id": row["id"],
            "number": row["number"],
            "text": row["text"],
            "s3_url": minio_client.get_presigned_url(BUCKET_NAME, object_name),
            "text_preview": row["text"] or "",
            "concepts": [{"name": c["name"], "domain": "General", "salience": c.get("salience")}
                         for c in row.get("concepts", []) if c and c.get("name")],
            "elements": elements,
            "course_id": course_id,
            "course_title": course_title,
        })
    return out

@app.get("/source/course/{course_id}/sections", response_model=List[Dict[str, Any]], dependencies=[Depends(require_platform_reader)])
def get_course_sections(course_id: str):
    """ALL sections of a course. Logs the count, so a 200 with nothing in it shows in the api log."""
    sections = _course_sections(course_id)
    print(f"[sections] {course_id}: {len(sections)} section(s){' (EMPTY)' if not sections else ''}")
    return sections


def _course_sections(course_id: str):
    """
    Returns ALL sections (including nested subsections) for a specific course.
    Uses pre-computed concept summaries or COVERS relationships.
    """
    reader = get_source_reader()
    if reader is not None:
        return _port_course_sections(reader, get_alignment_store(reader), course_id)
    query = """
    MATCH (c:Course {id: $course_id})-[:HAS_SECTION*]->(s:Section)
    
    // Try to get concepts from:
    // 1. Pre-computed summary property
    // 2. Direct COVERS relationship (rolled up)
    // 3. Linked slides (HAS_SLIDE)
    // Normalize via CanonicalConcept to collapse duplicates/synonyms
    
    OPTIONAL MATCH (s)-[:COVERS]->(con:Concept)
    OPTIONAL MATCH (con)-[:ALIGNS_TO]->(cc1:CanonicalConcept)
    WITH s, collect(DISTINCT coalesce(cc1.name, con.name)) as covered_concepts
    
    OPTIONAL MATCH (s)-[:HAS_SLIDE]->(sl:Slide)-[t:TEACHES]->(slide_con:Concept)
    WHERE coalesce(t.salience, 0) >= 0.5
    OPTIONAL MATCH (slide_con)-[:ALIGNS_TO]->(cc2:CanonicalConcept)
    WITH s, covered_concepts, collect(DISTINCT coalesce(cc2.name, slide_con.name)) as slide_concepts
    
    RETURN s.id as id, 
           s.title as title, 
           s.level as level,
           [(p:Section)-[:HAS_SECTION]->(s) | p.id][0] as parent_id,
           size([(s)-[:HAS_SLIDE]->(x:Slide) | x]) as slide_count,
           // Priority: Property > COVERS > HAS_SLIDE > Empty
           coalesce(s.concept_summary, covered_concepts[0..10], slide_concepts[0..10], []) as concepts
    ORDER BY coalesce(s.start_page, 0), s.id
    """
    sections = neo4j_client.execute_query(query, {"course_id": course_id})
    
    # Get course-level concepts as a last resort fallback for the UI
    # But only if a section truly has NO concepts
    course_concepts_query = """
    MATCH (c:Course {id: $course_id})-[:HAS_SLIDE]->(sl:Slide)-[t:TEACHES]->(con:Concept)
    WHERE coalesce(t.salience, 0) >= 0.5
    OPTIONAL MATCH (con)-[:ALIGNS_TO]->(cc:CanonicalConcept)
    RETURN collect(DISTINCT coalesce(cc.name, con.name))[0..10] as course_concepts
    """
    course_result = neo4j_client.execute_query(course_concepts_query, {"course_id": course_id})
    course_concepts = course_result[0]["course_concepts"] if course_result else []
    
    formatted_results = []
    for row in sections:
        concepts = row["concepts"]
        inherited = not concepts
        if inherited:
            concepts = course_concepts
            
        formatted_results.append({
            "id": row["id"],
            "title": row["title"],
            "level": row.get("level", 0),
            "parent_id": row.get("parent_id"),
            "concepts": concepts,
            "slide_count": row.get("slide_count", 0),
            "concepts_inherited": inherited
        })
        
    return formatted_results

@app.get("/source/slide/{slide_id}", response_model=SourceSlide, dependencies=[Depends(require_platform_reader)])
def get_slide_details(slide_id: str):
    """
    Returns metadata + S3 Presigned URL for the slide image.
    """
    reader = get_source_reader()
    if reader is not None:
        return _port_slide_details(reader, get_alignment_store(reader), slide_id)
    # 1. Fetch Metadata and Concepts from Neo4j
    # Normalize concepts via CanonicalConcept to collapse duplicates/synonyms
    query = """
    MATCH (s:Slide {id: $id})
    OPTIONAL MATCH (s)-[t:TEACHES]->(c:Concept)
    OPTIONAL MATCH (c)-[:ALIGNS_TO]->(cc:CanonicalConcept)
    WITH s, coalesce(cc.name, c.name) as display_name, max(t.salience) as salience
    WITH s, collect(DISTINCT {name: display_name, salience: salience}) as concepts
    RETURN s.id as id, s.number as number, s.text as text, s.elements as elements, concepts,
           [(co:Course)-[:HAS_SLIDE]->(s) | {id: co.id, title: co.title, filename: co.filename}][0] as course
    """
    results = neo4j_client.execute_query(query, {"id": slide_id})
    
    if not results:
        raise HTTPException(status_code=404, detail="Slide not found")
        
    row = results[0]
    
    # 2. Construct S3 URL
    # Assuming slide_id format is {course_id}_p{page_num}
    # And image stored at images/{course_id}/page_{page_num}.png
    # We need to parse course_id and page_num from slide_id or store them in graph
    
    parts = slide_id.rsplit("_p", 1)
    if len(parts) != 2:
         # Fallback or error
         course_id = "unknown"
         page_num = "1"
    else:
        course_id = parts[0]
        page_num = parts[1]
        
    # Find the page image dynamically since it's under a base_name folder
    prefix = f"{course_id}/generated/"
    objects = minio_client.list_objects(BUCKET_NAME, prefix=prefix, recursive=True)
    
    object_name = None
    target_page_name = f"page_{page_num}.png"
    for obj in objects:
        if obj.object_name.endswith(f"/pages/{target_page_name}"):
            object_name = obj.object_name
            break
            
    if not object_name:
        # Fallback to old path just in case
        object_name = f"{course_id}/generated/pages/{target_page_name}"
        
    s3_url = minio_client.get_presigned_url(BUCKET_NAME, object_name)
    
    # 3. Format Concepts
    concepts = []
    for c in row.get("concepts", []):
        if c and c.get("name"): # check if not null and has name
            concepts.append(ConceptNode(
                name=c.get("name"), 
                domain="General",
                salience=c.get("salience")
            ))
            
    # 4. Parse Elements
    elements = []
    if row.get("elements"):
        try:
            elements = json.loads(row["elements"])
        except:
            elements = []
            
    return SourceSlide(
        id=row["id"],
        s3_url=s3_url,
        text_preview=row["text"] if row["text"] else "",
        concepts=concepts,
        elements=elements,
        number=row.get("number"),
        course_id=(row.get("course") or {}).get("id"),
        course_title=_course_name(row["course"]) if row.get("course") else None,
    )

@app.get("/source/embedded-images/{course_id}", dependencies=[Depends(require_platform_reader)])
def get_embedded_images(course_id: str):
    """
    Returns all embedded images extracted from a course's source documents.
    These are diagrams, charts, photos, etc. extracted during ingestion.
    Includes coordinates and canvas size for proper scaling.
    """
    reader = get_source_reader()
    if reader is not None:
        return _port_embedded_images(reader, course_id)
    # List objects in the course's generated folder
    try:
        objects_list = list_generated_objects(minio_client, BUCKET_NAME, course_id)
        
        # First, try to load text.json to get image coordinates
        image_metadata = {}
        text_json_path = next((obj.object_name for obj in objects_list if obj.object_name.endswith("/text.json")), None)
        
        if text_json_path:
            try:
                response = minio_client.get_object(BUCKET_NAME, text_json_path)
                text_data = json.loads(response.read().decode('utf-8'))
                response.close()
                response.release_conn()
                
                # Extract coordinates for Image elements
                for element in text_data:
                    if element.get("type") == "Image":
                        metadata = element.get("metadata", {})
                        image_path = metadata.get("image_path")
                        if image_path:
                            filename = os.path.basename(image_path)
                            coords = metadata.get("coordinates", {})
                            image_metadata[filename] = {
                                "coordinates": coords,
                                "page_number": metadata.get("page_number"),
                                # Canvas size might be in coordinates.layout_width/height or system.layout_width/height
                                "layout_width": coords.get("layout_width") or coords.get("system", {}).get("layout_width"),
                                "layout_height": coords.get("layout_height") or coords.get("system", {}).get("layout_height"),
                            }
            except Exception as e:
                print(f"Could not load text.json for {course_id}: {e}")
        
        images = []
        
        for obj in objects_list:
            if obj.is_dir or "/images/" not in obj.object_name:
                continue
            
            # Get presigned URL for each image
            url = minio_client.get_presigned_url(BUCKET_NAME, obj.object_name)
            filename = os.path.basename(obj.object_name)
            
            # Get coordinates if available
            meta = image_metadata.get(filename, {})
            coords = meta.get("coordinates", {})
            points = coords.get("points", [])
            
            # Calculate bounding box if points are available
            bbox = None
            if points and len(points) >= 2:
                xs = [p[0] for p in points]
                ys = [p[1] for p in points]
                bbox = {
                    "x": min(xs),
                    "y": min(ys),
                    "width": max(xs) - min(xs),
                    "height": max(ys) - min(ys)
                }
            
            images.append({
                "filename": filename,
                "url": url,
                "size": obj.size,
                "object_name": obj.object_name,
                "bbox": bbox,
                "canvas_width": meta.get("layout_width"),
                "canvas_height": meta.get("layout_height"),
                "page_number": meta.get("page_number")
            })
        
        return {"course_id": course_id, "images": images}
    except Exception as e:
        return {"course_id": course_id, "images": [], "error": str(e)}

@app.post("/source/embedded-images-for-slides", dependencies=[Depends(require_platform_reader)])
def get_embedded_images_for_slides(slide_ids: List[str]):
    """
    Given a list of slide IDs, returns all embedded images from the source courses.
    Slide ID format is {course_id}_p{page_num}.
    """
    reader = get_source_reader()
    if reader is not None:
        return _port_embedded_images_for_slides(reader, slide_ids)
    # Extract course IDs and map them to set of page numbers
    # Structure: { "course_id": {1, 2, 5} }
    course_pages = {}
    for slide_id in slide_ids:
        parts = slide_id.rsplit("_p", 1)
        if len(parts) == 2:
            c_id = parts[0]
            try:
                p_num = int(parts[1])
                if c_id not in course_pages:
                    course_pages[c_id] = set()
                course_pages[c_id].add(p_num)
            except ValueError:
                continue
    
    all_images = []
    for course_id, pages in course_pages.items():
        result = get_embedded_images(course_id)
        course_images = result.get("images", [])
        
        # Filter by page number
        # If page_number is missing in image metadata, we might include it or exclude it.
        # Safest is to exclude unless we are sure.
        for img in course_images:
            img_page = img.get("page_number")
            if img_page is not None and img_page in pages:
                all_images.append(img)
    
    return {"images": all_images}


@app.post("/source/resolve-image-urls", dependencies=[Depends(require_platform_reader)])
def resolve_image_urls(urls: List[str]):
    """
    Resolve stable minio:// URLs or object paths to fresh presigned URLs.
    
    Accepts URLs in formats:
    - minio://bucket/path/to/object
    - bucket/path/to/object (assumes training-content bucket if no bucket prefix)
    - Full presigned URLs (returns as-is if still valid, or regenerates)
    
    Returns a map of original URL -> fresh presigned URL.
    """
    reader = get_source_reader()
    if reader is not None:
        return _port_resolve_image_urls(reader, urls)
    result = {}
    
    for url in urls:
        try:
            bucket = BUCKET_NAME  # default bucket
            object_name = None
            
            if url.startswith("minio://"):
                # Parse minio:// URL
                path = url[8:]  # Remove "minio://"
                parts = path.split("/", 1)
                if len(parts) == 2:
                    bucket = parts[0]
                    object_name = parts[1]
                else:
                    object_name = parts[0]
            elif url.startswith("http://") or url.startswith("https://"):
                # It's already a full URL - extract the object path
                # URL format: http://host:port/bucket/object/path?query
                from urllib.parse import urlparse, unquote
                parsed = urlparse(url)
                path_parts = parsed.path.lstrip("/").split("/", 1)
                if len(path_parts) >= 2:
                    bucket = path_parts[0]
                    object_name = unquote(path_parts[1])
                else:
                    # Can't parse, skip
                    result[url] = url
                    continue
            else:
                # Assume it's a path like "bucket/path" or just "path"
                parts = url.split("/", 1)
                if len(parts) == 2 and parts[0] in ["training-content", "published"]:
                    bucket = parts[0]
                    object_name = parts[1]
                else:
                    object_name = url
            
            if object_name:
                fresh_url = minio_client.get_presigned_url(bucket, object_name)
                result[url] = fresh_url
            else:
                result[url] = url
                
        except Exception as e:
            print(f"Error resolving URL {url}: {e}")
            result[url] = url  # Return original if error
    
    return {"urls": result}


@app.get("/source/resolve-image-url", dependencies=[Depends(require_platform_reader)])
def resolve_single_image_url(url: str):
    """
    Resolve a single stable URL to a fresh presigned URL.
    Convenience endpoint for single URL resolution.
    """
    reader = get_source_reader()
    if reader is not None:
        return _port_resolve_image_url(reader, url)
    result = resolve_image_urls([url])
    resolved = result.get("urls", {}).get(url, url)
    return {"original": url, "presigned": resolved}

@app.get("/search/concepts", response_model=List[str], dependencies=[Depends(require_platform_reader)])
def search_concepts(q: str):
    """
    Semantic search for specific topics. Returns list of Slide IDs.
    """
    reader = get_source_reader()
    if reader is not None:
        return _port_search_concepts(reader, q)
    try:
        # Weaviate NearText search
        response = weaviate_client.client.query.get(
            "SlideText", ["slide_id"]
        ).with_near_text({
            "concepts": [q]
        }).with_limit(10).do()
        
        slides = []
        if "data" in response and "Get" in response["data"] and "SlideText" in response["data"]["Get"]:
            for item in response["data"]["Get"]["SlideText"]:
                slides.append(item["slide_id"])
                
        return slides
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/source/graph/concept/{name}", response_model=List[str], dependencies=[Depends(require_platform_reader)])
def get_slides_by_concept(name: str):
    """
    Returns all slides linked to this concept.
    """
    reader = get_source_reader()
    if reader is not None:
        return _port_slides_by_concept(reader, name)
    query = """
    MATCH (s:Slide)-[:TEACHES]->(c:Concept {name: $name}) 
    RETURN s.id as id
    """
    results = neo4j_client.execute_query(query, {"name": name})
    return [row["id"] for row in results]

@app.get("/source/filters", response_model=Dict[str, List[str]], dependencies=[Depends(require_platform_reader)])
def get_source_filters():
    """
    Returns distinct values for faceted filters.
    """
    reader = get_source_reader()
    if reader is not None:
        return _port_source_filters(reader)
    filters = {
        "origins": [],
        "domains": [],
        "intents": [],
        "types": []
    }
    
    # Origins (Business Units)
    res = neo4j_client.execute_query("MATCH (c:Course) RETURN distinct c.business_unit as val ORDER BY val")
    filters["origins"] = [r["val"] for r in res if r["val"]]
    blank = neo4j_client.execute_query(
        "MATCH (c:Course) WHERE c.business_unit IS NULL OR trim(c.business_unit) = '' RETURN count(c) as n")
    if blank and blank[0]["n"] and "Uncategorized" not in filters["origins"]:
        filters["origins"].append("Uncategorized")
    
    # Domains (Mapped to Engineering Discipline)
    res = neo4j_client.execute_query("MATCH (c:Course) RETURN distinct c.discipline as val ORDER BY val")
    filters["domains"] = [r["val"] for r in res if r["val"]]
    
    # Intents (Pedagogical Intent - currently checking Slide, might be empty if not ingested)
    res = neo4j_client.execute_query("MATCH (s:Slide) RETURN distinct s.pedagogical_intent as val ORDER BY val")
    filters["intents"] = [r["val"] for r in res if r["val"]]
    
    # Asset Types (Checking Slide, might be empty)
    res = neo4j_client.execute_query("MATCH (s:Slide) RETURN distinct s.asset_type as val ORDER BY val")
    filters["types"] = [r["val"] for r in res if r["val"]]
    
    return filters

@app.get("/source/heatmap/{term}", dependencies=[Depends(require_platform_reader)])
def get_concept_heatmap(term: str):
    """
    Returns heatmap data for a concept term, using salience scores.
    Output: {
        "items": { 
            "course_id_1": { "score": 1.5, "type": "course" },
            "slide_id_1": { "score": 0.8, "type": "slide" }
        }
    }
    """
    reader = get_source_reader()
    if reader is not None:
        return _port_heatmap(reader, get_alignment_store(reader), term)
    query = """
    WITH toLower($term) as term
    // 1. Find matching concepts (direct & synonyms)
    MATCH (c:Concept) WHERE toLower(c.name) CONTAINS term
    WITH c as direct_hit
    
    // Find synonyms via CanonicalConcept (if any)
    OPTIONAL MATCH (direct_hit)-[:ALIGNS_TO]->(cc:CanonicalConcept)<-[:ALIGNS_TO]-(synonym:Concept)
    
    // Aggregate all related concepts into a single list
    WITH collect(distinct direct_hit) + collect(distinct synonym) as all_concepts
    UNWIND all_concepts as c
    WITH distinct c WHERE c IS NOT NULL
    
    // 2. Find Slides with Salience
    MATCH (s:Slide)-[r:TEACHES]->(c)
    // Default salience to 0.5 if missing
    WITH s, sum(coalesce(r.salience, 0.5)) as total_score
    
    // 3. Aggregate to Course
    MATCH (course:Course)-[:HAS_SLIDE]->(s)
    
    RETURN course.id as course_id, s.id as slide_id, total_score as slide_score
    """
    
    results = neo4j_client.execute_query(query, {"term": term})
    
    heatmap = {}
    
    # Aggregate results
    for row in results:
        c_id = row["course_id"]
        s_id = row["slide_id"]
        score = row["slide_score"]
        
        # Store Slide Score
        heatmap[s_id] = {"score": score, "type": "slide"}
        
        # Aggregate Course Score
        if c_id not in heatmap:
            heatmap[c_id] = {"score": 0, "type": "course"}
        # Use MAX aggregation so the course color reflects the "hottest" content inside it
        heatmap[c_id]["score"] = max(heatmap[c_id]["score"], score)
        
    return heatmap

@app.post("/source/search", response_model=List[Dict[str, Any]], dependencies=[Depends(require_platform_reader)])
def search_source_tree(request: SearchRequest):
    """
    Advanced search with faceted filters.
    Returns a pruned tree structure containing only matching nodes.
    """
    reader = get_source_reader()
    if reader is not None:
        return _port_search_source_tree(reader, get_alignment_store(reader), request)
    params = {}
    
    # 1. Semantic Search (if query provided)
    candidate_ids = []
    if request.query:
        try:
            # Weaviate NearText search with certainty threshold
            print(f"Searching Weaviate for: {request.query}")
            response = weaviate_client.client.query.get(
                "SlideText", ["slide_id"]
            ).with_near_text({
                "concepts": [request.query],
                "certainty": 0.6  # Lowered to 0.6 to capture relevant matches (e.g. "Assemblies" ~0.68)
            }).with_limit(50).do()
            
            print(f"Weaviate raw response: {response}")
            
            if "data" in response and "Get" in response["data"] and "SlideText" in response["data"]["Get"]:
                candidate_ids = [item["slide_id"] for item in response["data"]["Get"]["SlideText"]]
                print(f"Found {len(candidate_ids)} candidate slide IDs: {candidate_ids}")
            
            if not candidate_ids:
                print(f"No semantic matches found for: {request.query}")
                return [] # No semantic matches
        except Exception as e:
            print(f"Weaviate search failed: {e}")
            import traceback
            traceback.print_exc()
            # Fallback or return empty? Let's return empty for now if query was explicit
            return []

    # 2. Build Cypher Query
    # Base pattern: BusinessUnit -> Course -> Slide
    query_parts = [
        "MATCH (c:Course)",
        "MATCH (c)-[:HAS_SLIDE]->(s:Slide)"
    ]
    
    where_clauses = []
    
    # Filter: Origin (Business Unit)
    if request.filters.get("origin"):
        # Assuming origin is the Business Unit name stored on Course
        # "Uncategorized" is how the tree names a null or blank business unit
        where_clauses.append("(c.business_unit = $origin OR ($origin = 'Uncategorized' AND "
                             "(c.business_unit IS NULL OR trim(c.business_unit) = '')))")
        params["origin"] = request.filters["origin"]
        
    # Filter: Domain (Mapped to Course.discipline)
    if request.filters.get("domain"):
        where_clauses.append("c.discipline = $domain")
        params["domain"] = request.filters["domain"]

    # Filter: Pedagogical Intent
    if request.filters.get("intent"):
        where_clauses.append("s.pedagogical_intent = $intent")
        params["intent"] = request.filters["intent"]

    # Filter: Asset Type
    if request.filters.get("type") and request.filters["type"] != "All Types":
        # Case-insensitive match for asset type
        where_clauses.append("toLower(s.asset_type) = toLower($type)")
        params["type"] = request.filters["type"]

    # Filter: Candidate IDs from Semantic Search
    if request.query:
        where_clauses.append("s.id IN $candidate_ids")
        params["candidate_ids"] = candidate_ids

    if where_clauses:
        query_parts.append("WHERE " + " AND ".join(where_clauses))

    # Return structure
    # We want to reconstruct the tree: BU -> Course -> Slide
    # Need to fetch concepts for each slide first, normalized via CanonicalConcept
    query_parts.append("""
    WITH c, s
    OPTIONAL MATCH (s)-[t:TEACHES]->(con:Concept)
    OPTIONAL MATCH (con)-[:ALIGNS_TO]->(cc:CanonicalConcept)
    WITH c, s, coalesce(cc.name, con.name) as display_name, con.domain as domain, max(t.salience) as salience
    WITH c, s, collect(DISTINCT {name: display_name, domain: domain, salience: salience}) as concepts
    RETURN c.business_unit as bu, 
           c.id as course_id, 
           c.title as course_title, 
           c.discipline as discipline,
           collect(distinct {
               id: s.id, 
               number: s.number, 
               text: s.text,
               s3_url: s.s3_url,
               concepts: [x IN concepts WHERE x.name IS NOT NULL]
           }) as slides
    ORDER BY bu, course_title
    """)
    
    final_query = "\n".join(query_parts)
    
    results = neo4j_client.execute_query(final_query, params)
    
    # 3. Reconstruct Tree
    tree = {}
    for row in results:
        bu = row.get("bu", "Uncategorized")
        if bu not in tree:
            tree[bu] = {"name": bu, "type": "BusinessUnit", "children": []}
            
        # Process slides to generate S3 URLs
        slides = row["slides"]
        for slide in slides:
            # Generate S3 URL dynamically as it's not stored in DB
            try:
                parts = slide["id"].rsplit("_p", 1)
                if len(parts) == 2:
                    c_id = parts[0]
                    page_num = parts[1]
                    object_name = f"{c_id}/generated/pages/page_{page_num}.png"
                    slide["s3_url"] = minio_client.get_presigned_url(BUCKET_NAME, object_name)
            except Exception as e:
                print(f"Failed to generate S3 URL for slide {slide['id']}: {e}")

        # Add Course
        course_entry = {
            "id": row["course_id"],
            "name": row["course_title"],
            "type": "Course",
            "engineering_discipline": row.get("discipline"),
            "slides": slides, # Direct slides list with populated URLs
            "has_children": True
        }
        tree[bu]["children"].append(course_entry)

    return list(tree.values())

# --- B. The Builder Module ---

@app.get("/source/fixture-asset/{name}")
def get_fixture_asset(name: str, exp: Optional[str] = None, sig: Optional[str] = None):
    """Serves image and page bytes by '<12hex>--<name>'. Only with SOURCE_READER=fixture or store.
    <img> sends no bearer, so live assets need the signed link a guarded route handed out (b4)."""
    from fastapi.responses import Response
    from src.workbench.source_reader import serves_assets
    reader = get_source_reader()
    if not serves_assets(reader):
        raise HTTPException(status_code=404, detail="Not found")
    if not fixture_mode() and not asset_links.valid(name, exp, sig):
        raise HTTPException(status_code=404, detail="Not found")
    asset = reader.asset(name)
    if asset is None:
        raise HTTPException(status_code=404, detail="Not found")
    headers = None if fixture_mode() else {"Cache-Control": "private, max-age=300", "Referrer-Policy": "no-referrer"}
    return Response(content=asset[0], media_type=asset[1], headers=headers)


@app.get("/source/formula.png")
def get_formula_png(tex: str = Query("", max_length=1000)):
    """One LaTeX expression drawn as a PNG (transparent, dark text) by matplotlib's math renderer.
    Token-free like the asset links, because <img> sends no bearer: it renders only the caller's own string
    (capped in length, cached, no TeX engine), reads no store and reveals nothing. 422 with a message when
    the expression can't be drawn, so the editor can say why instead of inserting a broken image."""
    from fastapi.responses import JSONResponse, Response
    from src.publishing.formula import FormulaError, render_formula
    try:
        png = render_formula(tex)
    except FormulaError as e:
        return JSONResponse(status_code=422, content={"detail": str(e)})
    return Response(content=png, media_type="image/png", headers={"Cache-Control": "public, max-age=86400"})


# The api holds the shared Neo4j admin credential; these routes add edges onto the platform's Slide nodes,
# so they are held unless enabled (ADR-0060 section 4.3 moves those edges into the workbench's own records).
# Every POST/PUT/PATCH/DELETE carries this guard or is in READ_ONLY_POSTS (tests/test_gap_wb_store_writes.py).
READ_ONLY_POSTS = {
    "/source/search",  # a vector search: reads Weaviate
    "/source/embedded-images-for-slides",  # lists and presigns source images: reads MinIO
    "/source/resolve-image-urls",  # presigns source images: reads MinIO
    "/settings/deck-template/inspect",  # reads an uploaded file and answers; stores nothing
    "/draft/paginate",  # paginates the plans given; reads the configured template mapping; stores nothing
}

# Mutating routes held by their own switch instead of require_store_writes, each with the guard it must carry (same test).
# Filled in below, next to each route.
OWN_SWITCH_POSTS: dict = {}

def require_store_writes():
    if not store_writes_on():
        raise HTTPException(status_code=403, detail="Writes to the shared graph are held (WB_STORE_WRITES is not on).")


def _can_review_or_503(user_id: str) -> bool:
    try:
        return can_review(user_id)
    except DeciderUnavailable as e:
        print(f"WARN: proposal review: decider unavailable: {e}")
        raise HTTPException(status_code=503, detail="The authorization service is unavailable.")


def require_can_review(current_user: User = Depends(get_current_user)) -> User:
    """Reviewing a proposal is the decider's call (contract section 4.4)."""
    if not _can_review_or_503(current_user.id):
        raise HTTPException(status_code=403, detail="Not permitted to review alignment proposals.")
    return current_user


@app.get("/alignment/review-access")
def alignment_review_access(current_user: User = Depends(get_current_user)):
    """Whether to show the Review entry, and whether a decision can be written. Flag off asks nothing of the decider."""
    writes = store_writes_on()
    if not alignment_review_ui_on():
        return {"enabled": False, "can_review": False, "writes_enabled": writes}
    return {"enabled": True, "can_review": _can_review_or_503(current_user.id), "writes_enabled": writes}


@app.get("/alignment/proposals", dependencies=[Depends(require_platform_reader)])
def list_alignment_proposals(course_id: str):
    if fixture_mode():
        return []
    return neo4j_client.execute_query(alignment.PROPOSALS_QUERY, {"cid": course_id})


class ProposalReview(BaseModel):
    concept_id: str
    canonical_id: str
    decision: Literal["accept", "reject"]


@app.post("/alignment/proposals/review", dependencies=[Depends(require_store_writes)])
def review_alignment_proposal(review: ProposalReview, current_user: User = Depends(require_can_review)):
    status = "accepted" if review.decision == "accept" else "rejected"
    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    rows = neo4j_client.execute_query(
        alignment.REVIEW_QUERY,
        {"concept_id": review.concept_id, "canonical_id": review.canonical_id,
         "status": status, "uid": current_user.id, "at": at},
    )
    if not rows or not rows[0]["n"]:
        raise HTTPException(status_code=404, detail="No open proposal for that pair")
    return {"concept_id": review.concept_id, "canonical_id": review.canonical_id,
            "status": status, "reviewed_by": current_user.id, "reviewed_at": at}


# --- Extraction review: model-found pieces of playbooks and the verdicts on them. Reads only fixtures and a fake
# ledger; no route here touches the graph, the vector store or a model. Every reviewer rule lives in ledger.record_verdict().
from dataclasses import asdict as _asdict
from src.extraction_review import pieces as _er_pieces, ledger as _er_ledger


def require_extraction_review_ui():
    if not extraction_review_ui_on():
        raise HTTPException(status_code=404, detail="Not found")


def require_extraction_review_writes():
    if not extraction_review_writes_on():
        raise HTTPException(status_code=403, detail="Recording verdicts is held (WB_EXTRACTION_REVIEW_WRITES is not on).")


# A verdict writes the review ledger, not the shared graph: its own switch, off by default (architect, 2026-12-19).
OWN_SWITCH_POSTS["/extraction-review/verdicts"] = require_extraction_review_writes


def _review_scopes_or_503(user_id: str) -> dict[str, str]:
    try:
        return dict(review_scopes_for(user_id))
    except DeciderUnavailable as e:
        print(f"WARN: extraction review: decider unavailable: {e}")
        raise HTTPException(status_code=503, detail="The authorization service is unavailable.")


def _er_piece_dict(piece, led) -> dict:
    d = _asdict(piece)
    d["lines"] = list(piece.lines)
    latest = led.latest(piece.doc_id, piece.piece_id, piece.text_sha256) if led else None
    d["latest"] = _er_ledger.entry_view(latest)
    return d


def _er_find(source, scopes: dict[str, str], doc_id: str, piece_id: str):
    for p in (source.pieces() if source else []):
        if p.doc_id == doc_id and p.piece_id == piece_id and p.scope in scopes:
            return p
    raise HTTPException(status_code=404, detail="Piece not found")


@app.get("/extraction-review/access")
def extraction_review_access(current_user: User = Depends(get_current_user)):
    """Which scopes the user may review. Flag off asks nothing of the decider."""
    writes = extraction_review_writes_on()
    if not extraction_review_ui_on():
        return {"enabled": False, "scopes": [], "source": None, "ledger": None, "writes_enabled": writes}
    scopes = _review_scopes_or_503(current_user.id)
    return {"enabled": True, "scopes": list(scopes),
            "source": "fixture" if _er_pieces.piece_source() else None,
            "ledger": "fake" if _er_ledger.ledger() else None, "writes_enabled": writes}


@app.get("/extraction-review/queue", dependencies=[Depends(require_extraction_review_ui)])
def extraction_review_queue(state: Literal["open", "decided"] = "open", current_user: User = Depends(get_current_user)):
    scopes = _review_scopes_or_503(current_user.id)
    source, led = _er_pieces.piece_source(), _er_ledger.ledger()
    if not scopes or source is None:
        return {"pieces": []}
    out = []
    for p in source.pieces():
        if p.scope not in scopes:
            continue
        d = _er_piece_dict(p, led)
        status = d["latest"]["status"] if d["latest"] else "unreviewed"
        if (state == "open") == (status == "unreviewed"):
            out.append(d)
    out.sort(key=lambda d: (d["kind"] != "warning", d["doc_id"], d["lines"][0]))
    return {"pieces": out}


@app.get("/extraction-review/piece", dependencies=[Depends(require_extraction_review_ui)])
def extraction_review_piece(doc_id: str, piece_id: str, current_user: User = Depends(get_current_user)):
    scopes = _review_scopes_or_503(current_user.id)
    source, led = _er_pieces.piece_source(), _er_ledger.ledger()
    piece = _er_find(source, scopes, doc_id, piece_id)
    history = led.history(piece.doc_id, piece.piece_id, piece.text_sha256) if led else []
    return {"piece": _er_piece_dict(piece, led), "source_lines": source.source_lines(piece),
            "history": [_er_ledger.entry_view(e) for e in history]}


class ExtractionVerdict(BaseModel):
    doc_id: str
    piece_id: str
    text_sha256: str
    status: str
    chosen_type: Optional[str] = None
    note: str = ""


@app.post("/extraction-review/verdicts", dependencies=[Depends(require_extraction_review_ui), Depends(require_extraction_review_writes)])
def extraction_review_verdict(body: ExtractionVerdict, current_user: User = Depends(get_current_user)):
    scopes = _review_scopes_or_503(current_user.id)
    source, led = _er_pieces.piece_source(), _er_ledger.ledger()
    if led is None:
        raise HTTPException(status_code=503, detail="No review ledger is configured.")
    piece = _er_find(source, scopes, body.doc_id, body.piece_id)
    if body.text_sha256 != piece.text_sha256:
        raise HTTPException(status_code=409, detail="This piece changed since you opened it. Reload it.")
    try:
        entry = _er_ledger.record_verdict(
            led, doc_id=piece.doc_id, piece_id=piece.piece_id, text_sha256=piece.text_sha256, status=body.status,
            reviewer_id=current_user.id, reviewer_role=scopes[piece.scope],
            facts=_er_ledger.PieceFacts(kind=piece.kind, type=piece.type, suggested_type=piece.suggested_type,
                                        source_changed=piece.source_changed),
            chosen_type=body.chosen_type, note=body.note)
    except _er_ledger.LedgerRuleError as e:
        raise HTTPException(status_code=422, detail=str(e))
    except _er_ledger.LedgerConflict:
        raise HTTPException(status_code=409, detail="Another verdict was recorded meanwhile. Reload it.")
    except _er_ledger.LedgerFault:
        raise HTTPException(status_code=500, detail="The review ledger refused this verdict. Nothing was recorded.")
    return _er_ledger.entry_view(entry)


def _require_owned(user_id, node_id):
    # Not found and not yours answer the same, so ids of other users' drafts are not revealed.
    rows = neo4j_client.execute_query(
        """
        MATCH (u:User {id: $uid})-[:OWNS]->(p:Project)-[:HAS_CHILD*0..]->(n)
        WHERE n.id = $id AND (n:Project OR n:TargetNode)
        RETURN n.id LIMIT 1
        """,
        {"uid": user_id, "id": node_id},
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Draft not found")


def _require_readable(user_id, node_id):
    # Reads: the owner, or an authz_id on the draft's reviewer list (architect, b4). The same 404 otherwise.
    rows = neo4j_client.execute_query(
        """
        MATCH (p:Project)-[:HAS_CHILD*0..]->(n)
        WHERE n.id = $id AND (n:Project OR n:TargetNode)
        OPTIONAL MATCH (u:User {id: $uid})-[o:OWNS]->(p)
        WITH n, p, o WHERE o IS NOT NULL OR $uid IN coalesce(p.reviewer_ids, [])
        RETURN n.id LIMIT 1
        """,
        {"uid": user_id, "id": node_id},
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Draft not found")


MAX_REVIEWERS = 50


@app.put("/draft/reviewers", dependencies=[Depends(require_store_writes)])
def set_draft_reviewers(project_id: str, request: dict = Body(...), current_user: User = Depends(get_current_user)):
    """
    Replaces the draft's reviewer list: authz_ids that may read it, but not write it. Owner only.
    """
    ids = request.get("reviewer_ids")
    if not isinstance(ids, list) or not all(isinstance(i, str) and i.strip() for i in ids):
        raise HTTPException(status_code=400, detail="reviewer_ids must be a list of authz_ids")
    ids = sorted({i.strip() for i in ids} - {current_user.id})
    if len(ids) > MAX_REVIEWERS:
        raise HTTPException(status_code=400, detail=f"at most {MAX_REVIEWERS} reviewers")
    rows = neo4j_client.execute_query(
        """
        MATCH (u:User {id: $uid})-[:OWNS]->(p:Project {id: $id})
        SET p.reviewer_ids = $ids
        RETURN p.reviewer_ids AS reviewer_ids
        """,
        {"uid": current_user.id, "id": project_id, "ids": ids},
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Draft not found")
    return {"project_id": project_id, "reviewer_ids": rows[0]["reviewer_ids"]}


@app.get("/draft/reviewers/{project_id}")
def get_draft_reviewers(project_id: str, current_user: User = Depends(get_current_user)):
    """
    The draft's reviewer list, for its owner and its reviewers.
    """
    _require_readable(current_user.id, project_id)
    rows = neo4j_client.execute_query(
        "MATCH (p:Project {id: $id}) RETURN coalesce(p.reviewer_ids, []) AS reviewer_ids",
        {"id": project_id},
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Draft not found")
    return {"project_id": project_id, "reviewer_ids": rows[0]["reviewer_ids"]}


@app.post("/draft/create", response_model=TargetDraftNode, dependencies=[Depends(require_store_writes)])
def create_draft_project(title: str, current_user: User = Depends(get_current_user)):
    """
    Initializes a new empty consolidation project linked to the current user.
    """
    import uuid
    project_id = str(uuid.uuid4())
    user_id = current_user.id
    
    query = """
    MATCH (u:User {id: $user_id})
    CREATE (p:Project:TargetNode {id: $id, title: $title, status: "empty", content_markdown: "", created_at: datetime(), source_deck_ids: []})
    MERGE (u)-[:OWNS]->(p)
    RETURN p.id as id, p.title as title, p.status as status, p.created_at as created_at
    """
    results = neo4j_client.execute_query(query, {"id": project_id, "title": title, "user_id": user_id})
    
    # Fallback if user node doesn't exist (shouldn't happen due to sync, but safety first)
    if not results:
        query_fallback = """
        CREATE (p:Project:TargetNode {id: $id, title: $title, status: "empty", content_markdown: "", created_at: datetime(), source_deck_ids: []})
        RETURN p.id as id, p.title as title, p.status as status, p.created_at as created_at
        """
        results = neo4j_client.execute_query(query_fallback, {"id": project_id, "title": title})

    row = results[0]
    created_at = row.get("created_at")
    if created_at and hasattr(created_at, 'iso_format'):
        created_at = created_at.iso_format()
    
    return TargetDraftNode(
        id=row["id"],
        title=row["title"],
        status=row["status"],
        created_at=created_at
    )

@app.get("/draft/list", response_model=List[TargetDraftNode])
def list_user_projects(current_user: User = Depends(get_current_user)):
    """
    Returns the projects the current user owns or reviews, each with the user's role on it.
    """
    user_id = current_user.id
    query = """
    MATCH (p:Project)
    OPTIONAL MATCH (u:User {id: $user_id})-[o:OWNS]->(p)
    WITH p, o WHERE o IS NOT NULL OR $user_id IN coalesce(p.reviewer_ids, [])
    RETURN p.id as id, p.title as title, p.status as status, p.created_at as created_at,
           CASE WHEN o IS NULL THEN "reviewer" ELSE "owner" END as role
    ORDER BY coalesce(p.created_at, datetime('1970-01-01T00:00:00Z')) DESC
    """
    results = neo4j_client.execute_query(query, {"user_id": user_id})
    
    projects = []
    for row in results:
        created_at = row["created_at"]
        if created_at and hasattr(created_at, 'iso_format'):
            created_at = created_at.iso_format()
            
        projects.append(TargetDraftNode(
            id=row["id"],
            title=row["title"],
            status=row["status"],
            created_at=created_at,
            role=row.get("role"),
        ))
    return projects

@app.post("/draft/node/add", response_model=TargetDraftNode, dependencies=[Depends(require_store_writes)])
def add_draft_node(parent_id: str, title: str, current_user: User = Depends(get_current_user)):
    """
    Adds a new Section/Module to the new outline.
    Defaults to 'technical' section type.
    """
    _require_owned(current_user.id, parent_id)
    import uuid
    node_id = str(uuid.uuid4())
    
    query = """
    MATCH (parent:Project|TargetNode {id: $parent_id})
    CREATE (child:TargetNode {
        id: $id, 
        title: $title, 
        status: "draft", 
        content_markdown: "",
        section_type: "technical"
    })
    MERGE (parent)-[:HAS_CHILD]->(child)
    RETURN child.id as id, child.title as title, child.status as status, child.section_type as section_type
    """
    # Note: parent could be Project or TargetNode
    results = neo4j_client.execute_query(query, {"parent_id": parent_id, "id": node_id, "title": title})
    
    if not results:
        raise HTTPException(status_code=404, detail="Parent node not found")
        
    row = results[0]
    
    return TargetDraftNode(
        id=row["id"],
        title=row["title"],
        parent_id=parent_id,
        status=row["status"],
        section_type=row.get("section_type", "technical")
    )

def slide_decks(slide_ids) -> Dict[str, str]:
    """{slide_id: course_id} for the slides that sit in a deck; ids it cannot place are left out."""
    reader = get_source_reader()
    if reader is not None:
        out = {}
        for sid in slide_ids:
            s = reader.slide(sid)
            if s and s.get("course_id"):
                out[sid] = s["course_id"]
        return out
    rows = neo4j_client.execute_query(
        "MATCH (c:Course)-[:HAS_SLIDE]->(s:Slide) WHERE s.id IN $ids RETURN s.id AS id, c.id AS course_id",
        {"ids": list(slide_ids)},
    )
    return {r["id"]: r["course_id"] for r in rows}


@app.put("/draft/node/map", dependencies=[Depends(require_store_writes)])
def map_slides_to_node(node_id: str, slide_ids: List[str], current_user: User = Depends(get_current_user)):
    """
    Links "Source Slides" to a "Target Node" (Drag & Drop action).
    Now performs a full sync: removes existing links and adds new ones.
    
    Includes "Smart Default" logic:
    - Queries source slides for their 'layout_style'
    - Calculates the majority layout
    - Sets 'suggested_layout' and 'target_layout' to the majority
    """
    _require_owned(current_user.id, node_id)
    decks = slide_decks(slide_ids)
    unknown = [sid for sid in dict.fromkeys(slide_ids) if sid not in decks]
    if unknown:
        raise HTTPException(status_code=400, detail=f"unknown source slides: {', '.join(unknown)}")
    deck_ids = list(dict.fromkeys(decks[sid] for sid in slide_ids))
    # 1. Get layouts of selected slides
    layout_query = """
    UNWIND $slide_ids as sid
    MATCH (s:Slide {id: sid})
    RETURN s.layout_style as layout
    """
    results = neo4j_client.execute_query(layout_query, {"slide_ids": slide_ids})
    
    layouts = [row["layout"] for row in results if row.get("layout")]
    
    # 2. Determine Majority Layout
    from collections import Counter
    if layouts:
        # Get the most common layout
        most_common = Counter(layouts).most_common(1)
        new_layout = most_common[0][0]
    else:
        # Fallback if no layouts found or no slides
        count = len(slide_ids)
        if count == 0:
            new_layout = "documentary"
        elif count == 2:
            new_layout = "split"
        elif count >= 3:
            new_layout = "grid"
        else:
            new_layout = "documentary"

    # 3. Update Node & Links
    query = """
    MATCH (t:TargetNode {id: $node_id})
    
    // Update layouts AND Status (Suggestion -> Draft if modified)
    SET t.target_layout = $layout,
        t.suggested_layout = $layout,
        t.source_slide_ids = $slide_ids,
        t.status = CASE WHEN t.status = 'suggestion' THEN 'draft' ELSE t.status END

    // The course records the decks its sources come from
    WITH t
    OPTIONAL MATCH (p:Project)-[:HAS_CHILD*]->(t)
    FOREACH (_ IN CASE WHEN p IS NULL THEN [] ELSE [1] END |
        SET p.source_deck_ids = coalesce(p.source_deck_ids, [])
            + [d IN $deck_ids WHERE NOT d IN coalesce(p.source_deck_ids, [])])

    // Clear old links
    WITH t
    OPTIONAL MATCH (t)-[r:DERIVED_FROM]->(:Slide)
    DELETE r

    // Clear SUGGESTED_SOURCE links (since we are rewriting the sources)
    WITH t
    OPTIONAL MATCH (t)-[r2:SUGGESTED_SOURCE]->(:Slide)
    DELETE r2
    
    // Create new links
    WITH t
    UNWIND $slide_ids as sid
    MATCH (s:Slide {id: sid})
    MERGE (t)-[:DERIVED_FROM]->(s)
    """
    neo4j_client.execute_query(query, {"node_id": node_id, "slide_ids": slide_ids, "layout": new_layout, "deck_ids": deck_ids})
    return {"status": "success", "mapped_slides": len(slide_ids), "auto_layout": new_layout}

class UnplacedResolve(BaseModel):
    node_id: str
    slide_id: str
    action: Literal["accept", "move", "dismiss", "restore"]
    target_node_id: Optional[str] = None


@app.post("/draft/unplaced/resolve", dependencies=[Depends(require_store_writes)])
def resolve_unplaced(body: UnplacedResolve, current_user: User = Depends(get_current_user)):
    """Settle one slide on the unassigned section: accept its suggested section, move it to another, or dismiss it."""
    _require_owned(current_user.id, body.node_id)
    rows = neo4j_client.execute_query(
        """
        MATCH (n:TargetNode {id: $nid})
        OPTIONAL MATCH (p:Project)-[:HAS_CHILD*]->(n)
        OPTIONAL MATCH (n)-[r:SUGGESTED_SOURCE|DERIVED_FROM]->(s:Slide {id: $sid})
        RETURN coalesce(n.is_unassigned, false) AS is_unassigned, p.id AS project_id,
               n.unplaced_suggestions AS suggestions, n.unplaced_resolved AS resolved, count(r) AS on_node,
               collect(type(r)) AS edges
        """,
        {"nid": body.node_id, "sid": body.slide_id},
    )
    row = rows[0] if rows else None
    if body.action == "restore":
        return _restore_unplaced(body, row, current_user)
    if not row or not row["is_unassigned"] or not row["on_node"]:
        raise HTTPException(status_code=404, detail="That slide is not on this unassigned section")

    def target_info(target_id):
        found = neo4j_client.execute_query(
            """
            MATCH (t:TargetNode {id: $tid})
            OPTIONAL MATCH (p:Project)-[:HAS_CHILD*]->(t)
            RETURN t.status AS status, coalesce(t.is_unassigned, false) AS is_unassigned, p.id AS project_id
            """,
            {"tid": target_id},
        )
        return found[0] if found else None

    target_id = None
    target = None
    if body.action == "accept":
        stored = next((d for d in parse_suggestions(row["suggestions"]) if d["slide_id"] == body.slide_id), None)
        target_id = stored.get("section_id") if stored else None
        target = target_info(target_id) if target_id else None
        if target is None or target["is_unassigned"] or target["project_id"] != row["project_id"]:
            raise HTTPException(status_code=409, detail="no suggested section")
    elif body.action == "move":
        target_id = body.target_node_id
        if not target_id or target_id == body.node_id:
            raise HTTPException(status_code=400, detail="move needs a different target section")
        target = target_info(target_id)
        if target is None or target["is_unassigned"] or target["project_id"] != row["project_id"]:
            raise HTTPException(status_code=400, detail="the target must be a section of the same project")
        _require_owned(current_user.id, target_id)

    if target_id is not None:
        if target["status"] == "suggestion":
            neo4j_client.execute_query(
                """
                MATCH (t:TargetNode {id: $tid})
                MATCH (s:Slide {id: $sid})
                MERGE (t)-[:SUGGESTED_SOURCE]->(s)
                SET t.suggested_order = CASE WHEN $sid IN coalesce(t.suggested_order, [])
                        THEN coalesce(t.suggested_order, []) ELSE coalesce(t.suggested_order, []) + [$sid] END,
                    t.also_relevant_ids = [x IN coalesce(t.also_relevant_ids, []) WHERE x <> $sid]
                """,
                {"tid": target_id, "sid": body.slide_id},
            )
        else:
            neo4j_client.execute_query(
                """
                MATCH (t:TargetNode {id: $tid})
                MATCH (s:Slide {id: $sid})
                MERGE (t)-[:DERIVED_FROM]->(s)
                SET t.source_slide_ids = CASE WHEN $sid IN coalesce(t.source_slide_ids, [])
                        THEN coalesce(t.source_slide_ids, []) ELSE coalesce(t.source_slide_ids, []) + [$sid] END,
                    t.also_relevant_ids = [x IN coalesce(t.also_relevant_ids, []) WHERE x <> $sid]
                """,
                {"tid": target_id, "sid": body.slide_id},
            )
            deck = slide_decks([body.slide_id]).get(body.slide_id)
            if deck:
                neo4j_client.execute_query(
                    """
                    MATCH (p:Project)-[:HAS_CHILD*]->(t:TargetNode {id: $tid})
                    SET p.source_deck_ids = coalesce(p.source_deck_ids, [])
                        + [d IN $deck_ids WHERE NOT d IN coalesce(p.source_deck_ids, [])]
                    """,
                    {"tid": target_id, "deck_ids": [deck]},
                )

    entry = {
        "slide_id": body.slide_id, "action": body.action, "target_node_id": target_id,
        "user": current_user.id, "at": datetime.now(timezone.utc).isoformat(),
    }
    if body.action == "dismiss":
        # which kind of link it was on the node, so Undo can put it back the same way
        entry["edge"] = "DERIVED_FROM" if "DERIVED_FROM" in (row.get("edges") or []) else "SUGGESTED_SOURCE"
    resolved = parse_resolved(row["resolved"]) + [entry]
    neo4j_client.execute_query(
        """
        MATCH (n:TargetNode {id: $nid})
        OPTIONAL MATCH (n)-[r:SUGGESTED_SOURCE|DERIVED_FROM]->(:Slide {id: $sid})
        DELETE r
        WITH DISTINCT n
        SET n.suggested_order = [x IN coalesce(n.suggested_order, []) WHERE x <> $sid],
            n.source_slide_ids = [x IN coalesce(n.source_slide_ids, []) WHERE x <> $sid],
            n.unplaced_resolved = $resolved
        """,
        {"nid": body.node_id, "sid": body.slide_id, "resolved": json.dumps(resolved)},
    )
    return {"status": "ok", "action": body.action, "slide_id": body.slide_id, "target_node_id": target_id}


def _restore_unplaced(body: UnplacedResolve, row, current_user: User):
    """Undo a dismissal: link the slide back onto the unassigned section the way it was linked."""
    if not row or not row["is_unassigned"]:
        raise HTTPException(status_code=404, detail="Not an unassigned section")
    if row["on_node"]:
        raise HTTPException(status_code=409, detail="That slide is already on this unassigned section")
    resolved = parse_resolved(row["resolved"])
    edge = restore_edge(resolved, body.slide_id)
    if edge is None:
        raise HTTPException(status_code=409, detail="Only a dismissed slide can be restored")
    if edge == "DERIVED_FROM":
        link = """
        MATCH (n:TargetNode {id: $nid})
        MATCH (s:Slide {id: $sid})
        MERGE (n)-[:DERIVED_FROM]->(s)
        SET n.source_slide_ids = CASE WHEN $sid IN coalesce(n.source_slide_ids, [])
                THEN coalesce(n.source_slide_ids, []) ELSE coalesce(n.source_slide_ids, []) + [$sid] END,
            n.unplaced_resolved = $resolved
        """
    else:
        link = """
        MATCH (n:TargetNode {id: $nid})
        MATCH (s:Slide {id: $sid})
        MERGE (n)-[:SUGGESTED_SOURCE]->(s)
        SET n.suggested_order = CASE WHEN $sid IN coalesce(n.suggested_order, [])
                THEN coalesce(n.suggested_order, []) ELSE coalesce(n.suggested_order, []) + [$sid] END,
            n.unplaced_resolved = $resolved
        """
    resolved.append({"slide_id": body.slide_id, "action": "restore", "target_node_id": None,
                     "user": current_user.id, "at": datetime.now(timezone.utc).isoformat()})
    neo4j_client.execute_query(link, {"nid": body.node_id, "sid": body.slide_id, "resolved": json.dumps(resolved)})
    return {"status": "ok", "action": "restore", "slide_id": body.slide_id, "target_node_id": None}


class UnplacedSuggest(BaseModel):
    node_id: str


@app.post("/draft/unplaced/suggest", dependencies=[Depends(require_store_writes)])
def suggest_unplaced(body: UnplacedSuggest, current_user: User = Depends(get_current_user)):
    """Suggest a section for every slide on the unassigned section from the outline as it is now: the reader's
    search and teaches lookup, no model. Edges and every other node are left alone."""
    from src.services.generator_service import suggest_for_existing_project
    _require_owned(current_user.id, body.node_id)
    head = neo4j_client.execute_query(
        """
        MATCH (n:TargetNode {id: $nid})
        OPTIONAL MATCH (p:Project)-[:HAS_CHILD*]->(n)
        OPTIONAL MATCH (n)-[r1:SUGGESTED_SOURCE]->(ss:Slide)
        OPTIONAL MATCH (n)-[:DERIVED_FROM]->(ds:Slide)
        RETURN coalesce(n.is_unassigned, false) AS is_unassigned, p.id AS project_id,
               p.source_deck_ids AS deck_ids, n.unplaced_suggestions AS suggestions,
               n.unplaced_resolved AS resolved, n.suggested_order AS suggested_order,
               n.source_slide_ids AS source_order, collect(distinct ss.id) AS suggested_ids,
               collect(distinct ds.id) AS source_ids
        """,
        {"nid": body.node_id},
    )
    row = head[0] if head else None
    if not row or not row["is_unassigned"] or not row.get("project_id"):
        raise HTTPException(status_code=404, detail="Not an unassigned section")
    reader = get_source_reader()
    if reader is None:
        raise HTTPException(status_code=503, detail="Suggestions need the source reader")
    on_node = list(dict.fromkeys(ordered_sources(row["suggested_ids"], row.get("suggested_order"))
                                 + ordered_sources(row["source_ids"], row.get("source_order"))))
    project_id = row["project_id"]
    section_rows = neo4j_client.execute_query(
        """
        MATCH (p:Project {id: $pid})-[:HAS_CHILD*]->(n:TargetNode)
        WHERE NOT coalesce(n.is_unassigned, false)
        RETURN DISTINCT n.id AS id, n.title AS title, n.key_concepts AS key_concepts,
               coalesce(n.is_placeholder, false) AS is_placeholder, n.order AS order
        ORDER BY n.order ASC
        """,
        {"pid": project_id},
    )
    sections = [{"id": r["id"], "title": r["title"], "key_concepts": r.get("key_concepts") or [],
                 "is_placeholder": bool(r.get("is_placeholder"))} for r in section_rows]
    text_rows = neo4j_client.execute_query(
        "MATCH (s:Slide) WHERE s.id IN $ids RETURN s.id AS id, s.text AS text", {"ids": on_node}) if on_node else []
    slide_text = {r["id"]: r.get("text") or "" for r in text_rows}
    course_ids = [d for d in (row.get("deck_ids") or []) if d]
    if not course_ids:
        course_rows = neo4j_client.execute_query(
            """
            MATCH (p:Project {id: $pid})-[:HAS_CHILD*]->(t:TargetNode)-[:DERIVED_FROM|SUGGESTED_SOURCE]->(s:Slide)
            MATCH (c:Course)-[:HAS_SLIDE]->(s)
            RETURN DISTINCT c.id AS id
            """,
            {"pid": project_id},
        )
        course_ids = [r["id"] for r in course_rows if r.get("id")]
    new_entries = suggest_for_existing_project(reader, sections, on_node, course_ids, slide_text)
    stored = merge_suggestions(row["suggestions"], new_entries, on_node)
    resolved = parse_resolved(row["resolved"]) + [{
        "slide_id": None, "action": "suggest", "target_node_id": None, "user": current_user.id,
        "at": datetime.now(timezone.utc).isoformat(), "count": len(new_entries),
    }]
    neo4j_client.execute_query(
        "MATCH (n:TargetNode {id: $nid}) SET n.unplaced_suggestions = $stored, n.unplaced_resolved = $resolved",
        {"nid": body.node_id, "stored": json.dumps(stored), "resolved": json.dumps(resolved)},
    )
    by_kind: Dict[str, int] = {}
    for e in new_entries:
        by_kind[e["kind"]] = by_kind.get(e["kind"], 0) + 1
    return {"status": "ok", "count": len(new_entries), "by_kind": by_kind}


def split_candidate(row) -> bool:
    """A section with more slides than one synthesis call is sent: a candidate to split in two."""
    if row.get("is_unassigned") or row.get("is_placeholder"):
        return False
    return len(row.get("source_refs") or row.get("suggested_source_ids") or []) > synthesis_slide_cap()


@app.put("/draft/node/content", dependencies=[Depends(require_store_writes)])
def update_node_content(node_id: str, request: dict = Body(...), current_user: User = Depends(get_current_user)):
    """
    Updates the content_markdown property of a TargetNode.
    Used for auto-saving edited synthesis content from the TipTap editor.
    """
    _require_owned(current_user.id, node_id)
    content_markdown = request.get("content_markdown", "")
    
    query = """
    MATCH (t:TargetNode {id: $node_id})
    SET t.content_markdown = $content
    RETURN t.id as id
    """
    result = neo4j_client.execute_query(query, {"node_id": node_id, "content": content_markdown})
    
    if not result:
        raise HTTPException(status_code=404, detail="Node not found")
    
    return {"status": "success", "node_id": node_id}

@app.put("/draft/node/layout", dependencies=[Depends(require_store_writes)])
def update_node_layout(node_id: str, request: dict = Body(...), current_user: User = Depends(get_current_user)):
    """
    Updates the target_layout property of a TargetNode.
    Used for selecting specific slide layouts (e.g. split, grid, hero).
    """
    _require_owned(current_user.id, node_id)
    target_layout = request.get("target_layout", "documentary")
    
    query = """
    MATCH (t:TargetNode {id: $node_id})
    SET t.target_layout = $layout
    RETURN t.id as id
    """
    result = neo4j_client.execute_query(query, {"node_id": node_id, "layout": target_layout})
    
    if not result:
        raise HTTPException(status_code=404, detail="Node not found")
    
    return {"status": "success", "node_id": node_id, "layout": target_layout}

@app.put("/draft/node/title", dependencies=[Depends(require_store_writes)])
def update_node_title(node_id: str, request: dict = Body(...), current_user: User = Depends(get_current_user)):
    """
    Updates the title of a TargetNode.
    Only allowed for non-mandatory sections (technical).
    """
    _require_owned(current_user.id, node_id)
    title = request.get("title", "")
    
    if not title.strip():
        raise HTTPException(status_code=400, detail="Title cannot be empty")
    
    # Check if this is a mandatory section
    check_query = """
    MATCH (t:TargetNode {id: $node_id})
    RETURN t.section_type as section_type
    """
    check_result = neo4j_client.execute_query(check_query, {"node_id": node_id})
    
    if not check_result:
        raise HTTPException(status_code=404, detail="Node not found")
    
    section_type = check_result[0].get("section_type", "technical")
    
    if section_type in ['introduction', 'mandatory_safety', 'mandatory_assessment']:
        raise HTTPException(status_code=403, detail="Cannot rename mandatory sections")
    
    query = """
    MATCH (t:TargetNode {id: $node_id})
    SET t.title = $title
    RETURN t.id as id
    """
    result = neo4j_client.execute_query(query, {"node_id": node_id, "title": title})
    
    return {"status": "success", "node_id": node_id, "title": title}

@app.get("/draft/concepts/{project_id}")
def get_section_concepts(project_id: str, current_user: User = Depends(get_current_user)):
    """Each section's concepts, their source slides and where else they are taught. Read only."""
    _require_readable(current_user.id, project_id)
    reader = get_source_reader()
    try:
        view = section_concepts.build_view(project_id, neo4j_client=neo4j_client, reader=reader,
                                           alignment=get_alignment_store(reader))
    except LookupError:
        raise HTTPException(status_code=404, detail="Draft not found")
    return {"sections": view}


class RemoveConceptRequest(BaseModel):
    node_id: str
    concept: str


@app.post("/draft/node/concept/remove", dependencies=[Depends(require_store_writes)])
def remove_section_concept(request: RemoveConceptRequest, current_user: User = Depends(get_current_user)):
    """Drops a concept from this section only. Never touches a Concept, another section, or an edge."""
    _require_owned(current_user.id, request.node_id)
    rows = neo4j_client.execute_query(section_concepts.PROJECT_OF_NODE, {"id": request.node_id})
    if not rows:
        raise HTTPException(status_code=404, detail="Section not found")
    view = section_concepts.build_view(rows[0]["id"], neo4j_client=neo4j_client, reader=get_source_reader())
    node = view.get(request.node_id)
    listed = [c["concept"] for c in node["concepts"]] if node else []
    if request.concept not in listed:
        raise HTTPException(status_code=404, detail="Concept not found on this section")
    if len(listed) == 1 and node["exported"]:
        raise HTTPException(status_code=409, detail="A section keeps at least one concept")
    remaining = [c for c in listed if c != request.concept]
    neo4j_client.execute_query(section_concepts.REMOVE_CONCEPT, {"id": request.node_id, "remaining": remaining})
    return {"node_id": request.node_id, "concepts": remaining}


@app.get("/draft/structure/{project_id}", response_model=List[TargetDraftNode])
def get_draft_structure(project_id: str, current_user: User = Depends(get_current_user)):
    """
    Returns the current "New" outline tree.
    """
    _require_readable(current_user.id, project_id)
    # This is a simplified traversal. Recursion might be needed for full tree.
    # For now, let's return flat list with parent_ids
    query = """
    MATCH (p:Project {id: $project_id})
    OPTIONAL MATCH (p)-[:HAS_CHILD*]->(n:TargetNode)
    RETURN n.id as id, n.title as title, n.status as status, n.content_markdown as content
    """ 
    # Accessing parent needs a bit more cypher or separate query.
    # Better query to get nodes and their parents
    query = """
    MATCH (p:Project {id: $project_id})
    WITH p
    MATCH (n:TargetNode) 
    WHERE (p)-[:HAS_CHILD*0..]->(n)
    OPTIONAL MATCH (parent)-[:HAS_CHILD]->(n)
    OPTIONAL MATCH (n)-[:DERIVED_FROM]->(s:Slide)
    OPTIONAL MATCH (n)-[:SUGGESTED_SOURCE]->(ss:Slide)
    RETURN n.id as id, n.title as title, n.status as status, n.content_markdown as content, 
           n.rationale as rationale, n.order as order, coalesce(n.is_unassigned, false) as is_unassigned,
           coalesce(n.is_placeholder, false) as is_placeholder,
           coalesce(n.section_type, 'technical') as section_type,
           n.target_layout as target_layout,
           n.slide_plans as slide_plans, n.slide_target as slide_target,
           coalesce(n.level, 0) as level,
           coalesce(n.also_relevant_ids, []) as also_relevant_ids,
           n.source_slide_ids as source_order,
           n.suggested_order as suggested_order,
           n.slides_synthesized as slides_synthesized,
           coalesce(n.slides_left_out, 0) as slides_left_out,
           n.unplaced_suggestions as unplaced_json, n.unplaced_resolved as resolved_json,
           parent.id as parent_id, 
           collect(distinct s.id) as source_refs,
           collect(distinct ss.id) as suggested_source_ids
    ORDER BY n.order ASC
    """
    results = neo4j_client.execute_query(query, {"project_id": project_id})
    
    nodes = []
    
    # Explicitly fetch the project node to ensure it's included as the root
    project_query = "MATCH (p:Project {id: $project_id}) RETURN p.id as id, p.title as title, p.status as status"
    project_result = neo4j_client.execute_query(project_query, {"project_id": project_id})
    
    if project_result:
        p_row = project_result[0]
        nodes.append(TargetDraftNode(
            id=p_row["id"],
            title=p_row["title"],
            parent_id=None, # Root has no parent
            status=p_row["status"] or "draft",
            content_markdown=None,
            source_refs=[],
            is_suggestion=False,
            suggested_source_ids=[],
            rationale=None,
            level=0
        ))

    titles_by_id = {r["id"]: r["title"] for r in results}
    for row in results:
        # Determine if it's a suggestion based on status
        is_suggestion = row["status"] == "suggestion"
        suggested_ids = ordered_sources(row["suggested_source_ids"], row.get("suggested_order"))
        source_ids = ordered_sources(row["source_refs"], row.get("source_order"))
        unplaced, dismissed = [], []
        if row.get("is_unassigned"):
            unplaced = unplaced_for_tree(row.get("unplaced_json"), suggested_ids + source_ids, titles_by_id)
            dismissed = dismissed_for_tree(row.get("resolved_json"), row.get("unplaced_json"),
                                           suggested_ids + source_ids, titles_by_id)
        
        nodes.append(TargetDraftNode(
            id=row["id"],
            title=row["title"],
            parent_id=row["parent_id"],
            status=row["status"] or "empty",
            content_markdown=row["content"],
            # in the order synthesis is sent them: the user's (or accepted evidence) order, strongest first
            source_refs=source_ids,
            is_suggestion=is_suggestion,
            suggested_source_ids=suggested_ids,
            unplaced=unplaced,
            dismissed=dismissed,
            also_relevant_ids=row.get("also_relevant_ids") or [],
            slides_synthesized=row.get("slides_synthesized"),
            slides_left_out=row.get("slides_left_out") or 0,
            split_candidate=split_candidate(row),
            synthesis_slide_cap=synthesis_slide_cap(),
            rationale=row["rationale"],
            order=row.get("order", 0),
            is_unassigned=row.get("is_unassigned") or False,
            is_placeholder=row.get("is_placeholder") or False,
            section_type=row.get("section_type", "technical"),
            target_layout=row.get("target_layout") or "documentary",
            slide_plans=plans_view({"id": row["id"], "title": row["title"], "content_markdown": row["content"],
                                    "target_layout": row.get("target_layout"), "source_refs": source_ids,
                                    "slide_plans": row.get("slide_plans")}),
            slide_target=row.get("slide_target"),
            level=row.get("level", 0)
        ))
    return nodes


# --- slide plans: what a section is paginated into (docs/contracts/deck-template.md; src/workbench/slide_plans.py)

NODE_PLANS_QUERY = """
MATCH (t:TargetNode {id: $id})
OPTIONAL MATCH (t)-[:DERIVED_FROM]->(s:Slide)
RETURN t.title AS title, t.content_markdown AS content_markdown, t.slide_plans AS slide_plans,
       t.target_layout AS target_layout, t.source_slide_ids AS source_order, collect(distinct s.id) AS source_refs
"""

# The write holds only if the plans and the content are still the ones read (a compare-and-set).
SAVE_PLANS_QUERY = """
MATCH (t:TargetNode {id: $id})
WHERE (($old IS NULL AND t.slide_plans IS NULL) OR t.slide_plans = $old)
  AND coalesce(t.content_markdown, '') = $old_content
SET t.slide_plans = $plans, t.content_markdown = $content
RETURN t.id AS id
"""

SET_SLIDE_TARGET_QUERY = """
MATCH (t:TargetNode {id: $id})
SET t.slide_target = $target
RETURN t.id AS id
"""


class SlidesBody(BaseModel):
    node_id: str
    rev: int
    plans: List[Dict[str, Any]]


class SlideTargetBody(BaseModel):
    node_id: str
    slide_target: Optional[StrictInt] = Field(None, ge=1, le=64)


class PaginateBody(BaseModel):
    plans: List[Dict[str, Any]]
    default_type: Optional[str] = None


def _read_template_mapping():
    """The configured template's mapping, or None when it cannot be read (the defaults then apply)."""
    try:
        return load_mapping(deck_template.configured_mapping())
    except Exception as e:
        print(f"WARN: pagination: the configured deck template mapping could not be read: {e}")
        return None


def _node_for_plans(node_id):
    rows = neo4j_client.execute_query(NODE_PLANS_QUERY, {"id": node_id})
    if not rows:
        raise HTTPException(status_code=404, detail="Node not found")
    r = rows[0]
    return {"id": node_id, "title": r.get("title") or "", "content_markdown": r.get("content_markdown"),
            "target_layout": r.get("target_layout"), "slide_plans": r.get("slide_plans"),
            "source_refs": ordered_sources(r.get("source_refs") or [], r.get("source_order"))}


@app.put("/draft/node/slides", dependencies=[Depends(require_store_writes)])
def save_node_slides(body: SlidesBody, current_user: User = Depends(get_current_user)):
    """Saves a section's slide plans and the content_markdown they join to, if `rev` is still the stored one."""
    _require_owned(current_user.id, body.node_id)
    node = _node_for_plans(body.node_id)
    current = plans_view(node)
    if body.rev != current["rev"]:
        raise HTTPException(status_code=409, detail={"reason": "stale", "rev": current["rev"]})
    plans = [dict(p) for p in body.plans]
    problems = validate_plans(plans, node["source_refs"])
    if problems:
        raise HTTPException(status_code=422, detail={"problems": problems})
    joined = joined_markdown(node["title"], plans)
    rev = body.rev + 1
    rows = neo4j_client.execute_query(SAVE_PLANS_QUERY, {
        "id": body.node_id, "old": node["slide_plans"] or None, "old_content": node["content_markdown"] or "",
        "plans": stored_json(rev, joined, plans), "content": joined})
    if not rows:
        raise HTTPException(status_code=409, detail={"reason": "stale", "rev": current["rev"]})
    return {"status": "success", "node_id": body.node_id, "rev": rev, "content_markdown": joined}


@app.put("/draft/node/slide-target", dependencies=[Depends(require_store_writes)])
def save_slide_target(body: SlideTargetBody, current_user: User = Depends(get_current_user)):
    """How many output slides synthesis aims for (null: one per source slide sent)."""
    _require_owned(current_user.id, body.node_id)
    if not neo4j_client.execute_query(SET_SLIDE_TARGET_QUERY, {"id": body.node_id, "target": body.slide_target}):
        raise HTTPException(status_code=404, detail="Node not found")
    return {"status": "success", "node_id": body.node_id, "slide_target": body.slide_target}


@app.post("/draft/paginate")
def paginate_plans(body: PaginateBody, current_user: User = Depends(get_current_user)):
    """The pages the plans given would make: stateless, so the editor can preview unsaved text."""
    plans = [dict(p) for p in body.plans]
    if body.default_type is not None and body.default_type not in SLIDE_TYPES:
        raise HTTPException(status_code=422, detail={"problems": [f"default_type must be one of {', '.join(SLIDE_TYPES)}"]})
    for p in plans:
        if body.default_type and "slide_type" not in p:
            p["slide_type"] = body.default_type
    problems = validate_plans(plans, None)
    if problems:
        raise HTTPException(status_code=422, detail={"problems": problems})
    mapping = _read_template_mapping()
    caps = pagination.capacities(mapping)
    pages = pagination.plan_pages(plans, caps, roles=mapping.roles if mapping else None)
    return {"pages": [pagination.page_json(p) for p in pages], "capacities": pagination.capacities_json(caps)}


@app.get("/draft/pages/{project_id}")
def get_draft_pages(project_id: str, current_user: User = Depends(get_current_user)):
    """The pages of every leaf section and of the whole deck, as the export would write them. Writes nothing."""
    _require_readable(current_user.id, project_id)
    try:
        return preview_pages(project_id, neo4j_client=neo4j_client, reader=get_source_reader(),
                             mapping=_read_template_mapping())
    except LookupError:
        raise HTTPException(status_code=404, detail="Project not found")

# --- C. The Synthesis Module ---

from fastapi import BackgroundTasks
from src.services.synthesis_service import SynthesisService, ordered_sources, synthesis_slide_cap

@app.post("/synthesis/trigger", dependencies=[Depends(require_store_writes)])
def trigger_synthesis(request: SynthesisRequest, background_tasks: BackgroundTasks, current_user: User = Depends(get_current_user)):
    """
    Triggers the DSPy generation logic via background task.
    """
    _require_owned(current_user.id, request.target_node_id)
    # 1. Gather Context - Verify node exists
    query = """
    MATCH (t:TargetNode {id: $id})
    RETURN t.id
    """
    results = neo4j_client.execute_query(query, {"id": request.target_node_id})
    if not results:
        raise HTTPException(status_code=404, detail="Target node not found")
    
    # 2. Update status to drafting
    neo4j_client.execute_query("""
        MATCH (n:TargetNode {id: $id}) SET n.status = 'drafting', n.synthesis_error = null
    """, {"id": request.target_node_id})
    
    # 3. Trigger Background Task
    service = SynthesisService()
    background_tasks.add_task(service.synthesize_node, request.target_node_id, request.tone_instruction)
    
    return {"status": "queued", "run_id": request.target_node_id}

SYNTHESIS_STATUS = {"drafting": "RUNNING", "complete": "SUCCESS", "error": "FAILURE"}


@app.get("/synthesis/status/{run_id}")
def get_synthesis_status(run_id: str, current_user: User = Depends(get_current_user)):
    """
    Polls the generation: run_id is the target node id; the node's status is the truth.
    """
    _require_readable(current_user.id, run_id)
    rows = neo4j_client.execute_query(
        "MATCH (n:TargetNode {id: $id}) RETURN n.status AS status", {"id": run_id})
    if not rows:
        raise HTTPException(status_code=404, detail="Node not found")
    node_status = rows[0]["status"]
    return {"run_id": run_id, "status": SYNTHESIS_STATUS.get(node_status, node_status), "node_status": node_status}


@app.get("/synthesis/preview/{node_id}")
def get_synthesis_preview(node_id: str, current_user: User = Depends(get_current_user)):
    """
    Fetches the generated text (once the synthesis run is done).
    """
    _require_readable(current_user.id, node_id)
    query = """
    MATCH (n:TargetNode {id: $id})
    RETURN n.content_markdown as content, n.status as status, n.synthesis_error as error
    """
    results = neo4j_client.execute_query(query, {"id": node_id})
    if not results:
        raise HTTPException(status_code=404, detail="Node not found")

    return {"content": results[0]["content"], "status": results[0]["status"], "error": results[0].get("error")}

# --- F. Curriculum Generator ---

@app.get("/templates/list")
def list_templates():
    """
    List all available curriculum templates from the templates directory.
    
    Returns a list of template names (without .yaml extension).
    """
    import os
    # Use absolute path from project root
    templates_dir = os.path.join(os.path.dirname(__file__), '..', '..', 'config', 'templates')
    templates_dir = os.path.abspath(templates_dir)
    
    print(f"[DEBUG] Looking for templates in: {templates_dir}")
    
    try:
        templates = []
        if os.path.exists(templates_dir):
            files = os.listdir(templates_dir)
            print(f"[DEBUG] Found files: {files}")
            
            for filename in files:
                if filename.endswith('.yaml'):
                    template_name = filename[:-5]  # Remove .yaml extension
                    templates.append({
                        "name": template_name,
                        "display_name": template_name.replace('_', ' ').title()
                    })
        else:
            print(f"[WARN] Templates directory does not exist: {templates_dir}")
        
        if not templates:
            # Return default if no templates found
            templates = [{"name": "standard", "display_name": "Standard"}]
        
        print(f"[DEBUG] Returning {len(templates)} templates: {[t['name'] for t in templates]}")
        return {"templates": templates}
    except Exception as e:
        print(f"Error listing templates: {e}")
        import traceback
        traceback.print_exc()
        return {"templates": [{"name": "standard", "display_name": "Standard"}]}

@app.post("/curriculum/generate", response_model=GenerateSkeletonResponse, dependencies=[Depends(require_store_writes)])
def generate_curriculum(request: GenerateSkeletonRequest, current_user: User = Depends(get_current_user)):
    """
    Generate a consolidated curriculum skeleton from selected source sections.
    
    This endpoint:
    1. Fetches concept summaries from selected sections
    2. Uses DSPy to intelligently merge concepts and eliminate redundancy
    3. Finds best matching slides for each generated section
    4. Creates a Project with TargetNodes in Neo4j
    
    Returns the generated project with suggested source slides.
    """
    from src.services.generator_service import GeneratorService
    
    service = GeneratorService(reader=get_source_reader())
    try:
        result = service.generate_skeleton(
            request.source_ids, 
            title=request.title or "New Curriculum",
            master_course_id=request.master_course_id,
            template_name=request.template_name or "standard",
            user_id=current_user.id
        )
        return result
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        service.close()


@app.post("/project/generate_skeleton", dependencies=[Depends(require_store_writes)])
def generate_project_skeleton(request: SkeletonRequest, background_tasks: BackgroundTasks, current_user: User = Depends(get_current_user)):
    """
    Starts the outline generation as a background job; poll GET /project/generate_skeleton/{job_id}.

    The job creates a Project with TargetNodes in 'suggestion' status.
    """
    job = outline_jobs.create_job(current_user.id)
    background_tasks.add_task(
        outline_jobs.run_job, job["job_id"], reader=get_source_reader(),
        selected_source_ids=request.selected_source_ids,
        title=request.title,
        master_course_id=request.master_course_id,
        template_name=request.template_name or "standard",
        user_id=current_user.id,
    )
    return {"job_id": job["job_id"], "status": "QUEUED", "steps": outline_jobs.STEPS}


@app.get("/project/generate_skeleton/{job_id}")
def get_generate_skeleton_job(job_id: str, current_user: User = Depends(get_current_user)):
    job = outline_jobs.read_job(job_id, current_user.id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    public = {k: v for k, v in job.items() if k not in ("owner", "boot")}
    start = job.get("started") or job["created"]
    elapsed = (job.get("finished") or time.time()) - start
    return {**public, "steps": outline_jobs.STEPS, "elapsed": round(max(elapsed, 0), 1)}


@app.post("/draft/node/accept", dependencies=[Depends(require_store_writes)])
def accept_suggested_node(node_id: str, current_user: User = Depends(get_current_user)):
    """
    Accept an AI-suggested node, converting it to a permanent draft.
    
    This:
    1. Changes status from 'suggestion' to 'draft'
    2. Converts SUGGESTED_SOURCE relationships to DERIVED_FROM
    3. Makes the suggestion permanent
    """
    _require_owned(current_user.id, node_id)
    query = """
    MATCH (t:TargetNode {id: $node_id})
    WHERE t.status = 'suggestion'
    
    // Update status
    SET t.status = 'draft'
    
    // Convert relationships
    WITH t
    OPTIONAL MATCH (t)-[r:SUGGESTED_SOURCE]->(s:Slide)
    OPTIONAL MATCH (c:Course)-[:HAS_SLIDE]->(s)
    DELETE r
    WITH t, collect(DISTINCT s) as slides, collect(DISTINCT c.id) as deck_ids
    FOREACH (slide IN slides | CREATE (t)-[:DERIVED_FROM]->(slide))
    // keep the stored order (strongest evidence first); synthesis sends the top of it
    WITH t, slides, deck_ids, [x IN slides | x.id] AS ids
    SET t.source_slide_ids = [x IN coalesce(t.suggested_order, []) WHERE x IN ids]
                           + [x IN ids WHERE NOT x IN coalesce(t.suggested_order, [])]

    // The course records the decks its sources come from
    WITH t, slides, deck_ids
    OPTIONAL MATCH (p:Project)-[:HAS_CHILD*]->(t)
    FOREACH (_ IN CASE WHEN p IS NULL THEN [] ELSE [1] END |
        SET p.source_deck_ids = coalesce(p.source_deck_ids, [])
            + [d IN deck_ids WHERE NOT d IN coalesce(p.source_deck_ids, [])])
    
    RETURN t.id as id, t.status as status, size(slides) as sources_accepted
    """
    
    results = neo4j_client.execute_query(query, {"node_id": node_id})
    
    if not results:
        raise HTTPException(status_code=404, detail="Node not found or already accepted")
    
    return {
        "status": "accepted",
        "node_id": results[0]["id"],
        "new_status": results[0]["status"],
        "sources_linked": results[0]["sources_accepted"]
    }

@app.delete("/draft/node/reject", dependencies=[Depends(require_store_writes)])
def reject_suggested_node(node_id: str, current_user: User = Depends(get_current_user)):
    """
    Reject an AI-suggested node.
    
    For mandatory sections (introduction, mandatory_safety, mandatory_assessment):
    - Clear suggested sources but keep the node
    - Convert to 'draft' status with empty sources
    
    For technical sections:
    - Delete the node entirely
    """
    _require_owned(current_user.id, node_id)
    # First check the section type
    check_query = """
    MATCH (t:TargetNode {id: $node_id})
    WHERE t.status = 'suggestion'
    RETURN t.section_type as section_type
    """
    
    check_results = neo4j_client.execute_query(check_query, {"node_id": node_id})
    
    if not check_results:
        raise HTTPException(status_code=404, detail="Node not found or already processed")
    
    section_type = check_results[0].get("section_type", "technical")
    
    # Mandatory sections: keep node, clear suggestions
    if section_type in ['introduction', 'mandatory_safety', 'mandatory_assessment']:
        query = """
        MATCH (t:TargetNode {id: $node_id})
        WHERE t.status = 'suggestion'
        
        // Delete suggested sources but keep the node
        OPTIONAL MATCH (t)-[r:SUGGESTED_SOURCE]->()
        DELETE r
        
        // Update status to draft
        SET t.status = 'draft'
        
        RETURN t.id as id, t.status as status
        """
        results = neo4j_client.execute_query(query, {"node_id": node_id})
        
        return {
            "status": "cleared",
            "node_id": node_id,
            "action": "suggestions_cleared"
        }
    else:
        # Technical sections: delete entirely
        query = """
        MATCH (t:TargetNode {id: $node_id})
        WHERE t.status = 'suggestion'
        
        DETACH DELETE t
        
        RETURN $node_id as deleted_id
        """
        neo4j_client.execute_query(query, {"node_id": node_id})
        
        return {
            "status": "rejected",
            "node_id": node_id,
            "action": "deleted"
        }


@app.get("/render/templates")
def list_templates():
    """
    The deck template in use: "standin" when none is configured, else "configured".
    """
    return {"templates": [deck_template.template_label()]}


# --- Deck template settings (docs/contracts/deck-template.md section 8) ---

MAX_TEMPLATE_BYTES = 64 * 1024 * 1024


def require_deck_template_ui():
    if not deck_template_ui_on():
        raise HTTPException(status_code=404, detail="The deck template settings are off (WB_DECK_TEMPLATE_UI is not on).")


def require_can_configure(current_user: User = Depends(get_current_user)) -> User:
    """Choosing the deck template changes every user's exports, so it is the decider's call and fails closed."""
    try:
        allowed = can_configure_templates(current_user.id)
    except DeciderUnavailable as e:
        print(f"WARN: deck template configuration: decider unavailable: {e}")
        raise HTTPException(status_code=503, detail="The authorization service is unavailable.")
    if not allowed:
        raise HTTPException(status_code=403, detail="Not permitted to configure the deck template.")
    return current_user


def _read_upload(file: UploadFile) -> bytes:
    data = file.file.read(MAX_TEMPLATE_BYTES + 1)
    if len(data) > MAX_TEMPLATE_BYTES:
        raise HTTPException(status_code=413, detail="The template is larger than 64 MB.")
    return data


def _store_503(e: DeckExportError):
    raise HTTPException(status_code=503, detail="; ".join(e.problems))


def _deck_template_state(user: Optional[User]) -> dict:
    try:
        cur = deck_template.current()
        mapping = load_mapping(cur.mapping_path)
        template = template_config.inspect_template(mapping.template_path)
    except DeckExportError as e:
        _store_503(e)
    can_configure = False
    if user is not None:
        try:
            can_configure = can_configure_templates(user.id)
        except DeciderUnavailable as e:
            print(f"WARN: deck template configuration: decider unavailable: {e}")
    source = (cur.saved or {}).get("source") or {}
    return {
        "source": cur.source,
        "store_enabled": deck_template.store_location() is not None,
        "can_configure": can_configure,
        "filename": source.get("filename"),
        "saved_by": source.get("saved_by"),
        "saved_at": source.get("saved_at"),
        "role_spec": template_config.role_spec(),
        "roles": mapping.roles,
        "template": template,
        "warnings": mapping_warnings(mapping),
    }


def _require_store():
    try:
        enabled = deck_template.store_location() is not None
    except DeckExportError as e:
        _store_503(e)
    if not enabled:
        raise HTTPException(status_code=409, detail="Saving a template needs DECK_TEMPLATE_STORE to be set.")


@app.get("/settings/deck-template/enabled")
def deck_template_enabled(user: Optional[User] = Depends(require_platform_reader)):
    """Whether the settings screen is on, for the gear. Reads no store and no template."""
    return {"enabled": deck_template_ui_on()}


@app.get("/settings/deck-template", dependencies=[Depends(require_deck_template_ui)])
def get_deck_template_settings(user: Optional[User] = Depends(require_platform_reader)):
    return _deck_template_state(user)


@app.post("/settings/deck-template/inspect", dependencies=[Depends(require_deck_template_ui)])
def inspect_deck_template(file: UploadFile = File(...), user: User = Depends(require_can_configure)):
    """Describes an uploaded .pptx for the mapping screen. Writes nothing."""
    try:
        return template_config.inspect_template(_read_upload(file))
    except template_config.TemplateRejected as e:
        raise HTTPException(status_code=422, detail="; ".join(e.problems))


@app.put("/settings/deck-template", dependencies=[Depends(require_deck_template_ui), Depends(require_store_writes)])
def save_deck_template(
    roles: str = Form(...),
    file: Optional[UploadFile] = File(None),
    user: User = Depends(require_can_configure),
):
    _require_store()
    try:
        parsed = json.loads(roles)
    except ValueError:
        raise HTTPException(status_code=422, detail={"problems": ["roles is not valid JSON"]})
    try:
        if file is not None:
            data, filename = _read_upload(file), os.path.basename(file.filename or "") or "template.pptx"
        else:
            saved = deck_template.saved_pptx()
            if saved is None:
                raise HTTPException(status_code=422, detail={"problems": ["No template is saved yet: upload a .pptx."]})
            data, filename = saved[0], (saved[1].get("source") or {}).get("filename") or "template.pptx"
        template_config.check_and_save(data, parsed, filename, user.email or user.id)
    except template_config.TemplateRejected as e:
        raise HTTPException(status_code=422, detail={"problems": e.problems})
    except DeckExportError as e:
        _store_503(e)
    return _deck_template_state(user)


@app.delete("/settings/deck-template", dependencies=[Depends(require_deck_template_ui), Depends(require_store_writes)])
def reset_deck_template(user: User = Depends(require_can_configure)):
    """Back to the deployment default: removes the pointer only, leaving the uploaded .pptx objects."""
    _require_store()
    try:
        deck_template.delete_saved()
    except DeckExportError as e:
        _store_503(e)
    return _deck_template_state(user)


RENDER_POLL_SECONDS = 1.0
PPTX_TYPE = "application/vnd.openxmlformats-officedocument.presentationml.presentation"


@app.post("/render/trigger", dependencies=[Depends(require_store_writes)])
def trigger_render(request: RenderRequest, background_tasks: BackgroundTasks, current_user: User = Depends(get_current_user)):
    """
    Renders in process (a background job) the project to PPTX/Typst.
    """
    _require_owned(current_user.id, request.project_id)
    # 1. Verify Project
    query = """
    MATCH (p:Project {id: $id})
    RETURN p.title AS title
    """
    results = neo4j_client.execute_query(query, {"id": request.project_id})
    if not results:
        raise HTTPException(status_code=404, detail="Project not found")

    project_title = results[0].get("title") or "Untitled_Project"

    file_extension = request.format.lower()
    if file_extension not in FORMATS:
        raise HTTPException(status_code=400, detail="format must be one of pptx, typ")

    override = None
    if file_extension == "pptx":
        readiness = render_readiness(request.project_id, neo4j_client=neo4j_client, reader=get_source_reader())
        reason = (request.render_anyway_reason or "").strip()
        if readiness and not (readiness["kind"] == "concept_overlap" and reason):
            raise HTTPException(status_code=409, detail=readiness)
        if readiness:
            override = {"reason": reason, "by": current_user.id,
                        "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}

    filename = output_filename(project_title, request.project_id, file_extension)

    job = create_job(request.project_id, filename, file_extension, current_user.id)
    background_tasks.add_task(
        run_job, job["run_id"], request.template_name or "standin",
        neo4j_client=neo4j_client, minio_client=minio_client, reader=get_source_reader(),
        override=override,
    )
    return {"status": "triggered", "filename": filename, "job": "render_local", "run_id": job["run_id"]}


@app.get("/render/events/{run_id}")
async def render_events(run_id: str):
    """
    SSE endpoint to stream render job status updates.
    The client subscribes to this after triggering a render.
    """
    if run_id.startswith("local-"):
        if read_job(run_id) is None:
            raise HTTPException(status_code=404, detail="Render job not found")

        async def local_events():
            last = None
            while True:
                job = read_job(run_id)
                if job is None:
                    yield {"event": "error", "data": json.dumps({"run_id": run_id, "status": "FAILURE", "error": "job vanished", "problems": []})}
                    return
                status = job["status"]
                if status != last:
                    last = status
                    yield {"event": "status", "data": json.dumps({"run_id": run_id, "status": status})}
                if status == "SUCCESS":
                    yield {"event": "complete", "data": json.dumps({
                        "run_id": run_id, "status": "SUCCESS", "filename": job["filename"],
                        "download_url": f"/render/file/{run_id}"})}
                    return
                if status == "FAILURE":
                    problems = job.get("problems") or []
                    yield {"event": "error", "data": json.dumps({
                        "run_id": run_id, "status": "FAILURE", "error": "; ".join(problems), "problems": problems})}
                    return
                await asyncio.sleep(RENDER_POLL_SECONDS)

        return EventSourceResponse(local_events())

    raise HTTPException(status_code=404, detail="Render job not found")


@app.get("/render/file/{run_id}")
def get_render_file(run_id: str):
    # No auth dependency: the UI opens this with window.open, which cannot send the bearer
    # token. The URL is a presigned-style capability (architect ruling): the run id is 128
    # CSPRNG bits, the file is found only through its own run's record, and the link answers
    # 404 once LINK_TTL_SECONDS have passed since the export finished.
    job = read_job(run_id)
    path = job_file(run_id) if job else None
    if path is None:
        raise HTTPException(status_code=404, detail="Render file not found")
    media = PPTX_TYPE if job["format"] == "pptx" else "text/plain"
    return FileResponse(path, filename=job["filename"], media_type=media,
                        headers={"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"})


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
