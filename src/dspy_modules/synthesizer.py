"""
DSPy module that turns a section's source slides into slide plans (title, type, markdown, sources, asset).
"""
import dspy
import json
import re
from typing import List, Dict, Any, Optional, Tuple

from src.publishing.image_ids import qualify_placeholders
from src.publishing.pagination import SLIDE_TYPES, capacities, capacities_json
from src.workbench.slide_plans import MAX_PLANS


class SynthesisOutputError(Exception):
    """The model's answer cannot be used. The message is a short reason shown on the section."""


# --- DSPy Signature ---

class GenerateSlidePlans(dspy.Signature):
    """
    Synthesize technical training content from multiple slides into a short run of new slides.

    CRITICAL: You must use ONLY the information provided in the slide_text.
    Do NOT invent facts, procedures, or technical details not present in the source material.
    The user instruction can modify tone, emphasis, or focus, but cannot add new information.

    You must:
    1. Merge the provided slide text into slides of cohesive Markdown. Aim for about target_slides slides.
    2. Use ONLY facts, procedures, and details explicitly stated in the slides.
    3. Each slide cites the source slides it uses in source_slide_ids, taken only from the ids given in
       slide_text as [slide <id>]. Copy each id exactly.
    4. Give each slide a slide_type from slide_types, and keep its markdown within that type's capacity.
    5. Use at most one asset per slide. Select the most relevant diagram or image from available_assets and
       put its placeholder {{asset_id}} in the markdown where it should appear. Copy each asset id exactly as
       listed in the available assets, including its '<deck>--' prefix, and name it in asset_id.
    6. Extract specific safety warnings into structured callouts.
    7. Format content according to the target layout requirements.
    8. DO NOT start a slide with the section title as a heading - the title is already displayed separately.
       Give each slide its own short title in the title field, and jump straight into the content.

    If the user instruction asks you to "focus on" or "emphasize" something, prioritize that content
    from the slides but do not fabricate new content to fulfill the request.

    Output must be valid JSON of this shape:
    {"slides": [{"title": string, "slide_type": string, "markdown_content": string,
                 "source_slide_ids": [string], "asset_id": string or null}],
     "callouts": [{"type": string, "text": string}]}
    """

    # Inputs
    slide_text: str = dspy.InputField(desc="Text of all source slides, each starting with [slide <id>] on its own line - this is the ONLY source of truth for content")
    available_assets: str = dspy.InputField(desc="List of available images/tables with IDs and descriptions")
    section_context: str = dspy.InputField(desc="Context about this section: its title and why it exists (rationale from the AI planner)")
    layout_guidance: str = dspy.InputField(desc="Specific formatting requirements based on the target slide layout")
    instruction: str = dspy.InputField(desc="User's goal for tone/focus (e.g. 'Focus on safety procedures') - cannot add new facts")
    target_slides: int = dspy.InputField(desc="About how many slides to write")
    slide_types: str = dspy.InputField(desc="JSON object: each slide type with its purpose and capacity (lines, chars_per_line, words, figures, table_rows)")

    # Output (JSON string)
    slide_plans: str = dspy.OutputField(desc="JSON object with slides (title, slide_type, markdown_content, source_slide_ids, asset_id) and callouts")


# --- Checks on the model's answer ---

_ARTIFACTS = [
    r'\*?\(End of slide content\)\*?',
    r'\*?End of slide\*?',
    r'\*?---END---\*?',
]


def _clean(markdown: str) -> str:
    for pattern in _ARTIFACTS:
        markdown = re.sub(pattern, '', markdown, flags=re.IGNORECASE)
    # Some models write a literal "\n" in the JSON string instead of a newline
    return markdown.strip().replace('\\n', '\n')


def _qualified_asset(asset_id, offered: List[str]) -> Optional[str]:
    """The offered id the model's asset_id stands for (exact, or a bare name ending one '<deck>--' id), else None."""
    if not isinstance(asset_id, str) or not asset_id.strip():
        return None
    probe = qualify_placeholders("{{" + asset_id.strip() + "}}", offered)
    found = probe[2:-2]
    return found if found in offered else None


MAX_TITLE = 500  # validate_plans refuses a longer title


def check_slides(raw_slides, slide_ids, offered_asset_ids, default_type, section_title="") -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """The model's slides, checked: (slides, dropped counts). Deterministic; no model involved.

    A slide's source ids and asset must be ones the model was given; its type one of SLIDE_TYPES (else
    default_type); its placeholders are qualified; an empty slide with no asset is dropped; at most MAX_PLANS
    are kept. section_title is accepted for the caller's symmetry and is not used by any check."""
    known = set(slide_ids or [])
    offered = list(dict.fromkeys(offered_asset_ids or []))
    dropped = {"unknown_source_ids": 0, "unknown_assets": 0, "unknown_types": 0, "empty_slides": 0}
    slides: List[Dict[str, Any]] = []
    for raw in raw_slides if isinstance(raw_slides, list) else []:
        if not isinstance(raw, dict):
            dropped["empty_slides"] += 1
            continue
        title = raw.get("title")
        title = title.strip()[:MAX_TITLE] if isinstance(title, str) else ""  # a longer title fails validate_plans
        md = raw.get("markdown_content")
        md = _clean(md) if isinstance(md, str) else ""
        md = qualify_placeholders(md, offered)

        sources = []
        for sid in raw.get("source_slide_ids") if isinstance(raw.get("source_slide_ids"), list) else []:
            if isinstance(sid, str) and sid in known:
                if sid not in sources:
                    sources.append(sid)
            else:
                dropped["unknown_source_ids"] += 1

        asset = None
        if raw.get("asset_id") not in (None, ""):
            asset = _qualified_asset(raw.get("asset_id"), offered)
            if asset is None:
                dropped["unknown_assets"] += 1

        slide_type = raw.get("slide_type")
        if slide_type not in SLIDE_TYPES:
            slide_type = default_type
            dropped["unknown_types"] += 1

        if not md and asset is None:
            dropped["empty_slides"] += 1
            continue
        if asset is not None and ("{{" + asset + "}}") not in re.sub(r"\{\{\s*([^{}\s]+)\s*\}\}", r"{{\1}}", md):
            md = (md + "\n\n" if md else "") + "{{" + asset + "}}"
        slides.append({"title": title, "slide_type": slide_type, "content_markdown": md,
                       "source_slide_ids": sources, "asset_id": asset})
    return slides[:MAX_PLANS], dropped


def _parse_plans(raw_output) -> Dict[str, Any]:
    """The answer as an object with a `slides` list, or SynthesisOutputError saying what was wrong."""
    text = (raw_output or "").strip() if isinstance(raw_output, str) else ""
    if text.startswith('```'):
        lines = text.split('\n')
        if lines[0].startswith('```'):
            lines = lines[1:]
        if lines and lines[-1].strip() == '```':
            lines = lines[:-1]
        text = '\n'.join(lines)
    try:
        data = json.loads(text)
    except ValueError:
        print(f"[ERROR] Failed to parse JSON from LLM; raw output: {text[:500]}...")
        raise SynthesisOutputError("The model's answer was not valid JSON.")
    if not isinstance(data, dict) or not isinstance(data.get("slides"), list):
        raise SynthesisOutputError("The model's answer had no list of slides.")
    return data


# --- The Module ---

class ContentSynthesizer(dspy.Module):
    """Module that synthesizes source slides into slide plans"""

    def __init__(self):
        super().__init__()
        # Use ChainOfThought like the OutlineHarmonizer
        self.generate = dspy.ChainOfThought(GenerateSlidePlans)

    def forward(self, slides: List[Dict[str, Any]], instruction: str, section_title: str = "", section_rationale: str = "", target_layout: str = "documentary", section_notes: List[Dict[str, Any]] = None, section_concepts: List[Dict[str, Any]] = None, target_slides: int = None, caps: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Args:
            slides: List of dicts with keys: id, text, assets (List[SourceAsset])
            instruction: User instructions
            section_title: Title of this section
            section_rationale: AI-generated rationale explaining why this section exists
            target_layout: Layout archetype (hero, documentary, split, grid, content_caption, table, blank)
            section_notes: Source section notes, dicts with title, summary, objectives; orientation only
            section_concepts: dicts with concept and terms (other names); focus only
            target_slides: about how many slides to write (default: one per slide given)
            caps: the capacity table (pagination.capacities); None for the defaults

        Returns:
            {"slides": [checked slide dicts], "callouts": [...], "dropped": {counts of what the checks removed}}
            Raises SynthesisOutputError when the answer cannot be read as slides.
        """

        # 1. Format Text Context
        slide_text_block = "\n\n".join([
            f"[slide {s['id']}]\n{s.get('text', '')}"
            for s in slides
        ])

        # 2. Format Asset Context (So the LLM knows what visuals exist)
        offered_ids = []
        asset_descriptions = []

        for s in slides:
            for asset in s.get('assets', []):
                # asset is expected to be a dict or SourceAsset object
                a_id = asset.get('asset_id') if isinstance(asset, dict) else asset.asset_id
                desc = asset.get('description', 'No description') if isinstance(asset, dict) else asset.description
                a_type = asset.get('type', 'image') if isinstance(asset, dict) else asset.type

                offered_ids.append(a_id)
                asset_descriptions.append(f"ID: {a_id} | Type: {a_type} | Slide: {s['id']} | Desc: {desc}")

        asset_context_block = "\n".join(asset_descriptions) if asset_descriptions else "No assets available"

        # 3. Build Section Context
        section_context_parts = []
        if section_title:
            section_context_parts.append(f"Section Title: {section_title}")
        if section_rationale:
            section_context_parts.append(f"Purpose: {section_rationale}")
        if section_concepts:
            lines = ["Concepts this section teaches (focus only: favour slide content about these; facts still come only from the slide text):"]
            for sc in section_concepts:
                line = f"- {sc['concept']}"
                if sc.get("terms"):
                    line += f" (also called: {'; '.join(sc['terms'])})"
                lines.append(line)
            section_context_parts.append("\n".join(lines))
        if section_notes:
            lines = ["Source section notes (orientation only; facts still come only from the slide text):"]
            for note in section_notes:
                line = f"- {note.get('title') or 'Untitled section'}"
                if note.get("summary"):
                    line += f": {note['summary']}"
                lines.append(line)
                if note.get("objectives"):
                    lines.append("  Objectives: " + "; ".join(note["objectives"]))
            section_context_parts.append("\n".join(lines))
        section_context_block = "\n".join(section_context_parts) if section_context_parts else "General content section"

        # 4. Build Layout-Specific Guidance
        layout_guidance = self._get_layout_guidance(target_layout)

        # 5. Debug Printing
        print(f"\n[DEBUG] Input Text Length: {len(slide_text_block)}")
        print(f"[DEBUG] Available Assets: {len(asset_descriptions)}")
        print(f"[DEBUG] Section Context: {section_context_block}")
        print(f"[DEBUG] Target Layout: {target_layout}")

        # 6. Call DSPy
        types_json = json.dumps(capacities_json(caps if caps is not None else capacities()), sort_keys=True)
        prediction = self.generate(
            slide_text=slide_text_block,
            available_assets=asset_context_block,
            section_context=section_context_block,
            layout_guidance=layout_guidance,
            instruction=instruction,
            target_slides=target_slides if target_slides else len(slides),
            slide_types=types_json,
        )

        # 7. Parse and check the answer
        data = _parse_plans(prediction.slide_plans)
        default_type = target_layout if target_layout in SLIDE_TYPES else "documentary"
        checked, dropped = check_slides(data["slides"], [s["id"] for s in slides], offered_ids,
                                        default_type, section_title)
        callouts = data.get("callouts")
        print(f"[DEBUG] Slides kept: {len(checked)}; dropped: {dropped}")
        return {"slides": checked, "callouts": callouts if isinstance(callouts, list) else [], "dropped": dropped}

    def _get_layout_guidance(self, layout: str) -> str:
        """
        Returns specific content formatting guidance based on the target slide layout.
        This helps the LLM generate content that fits the visual structure.
        """
        guidance = {
            "hero": """
LAYOUT: Hero (Title Slide)
FORMAT REQUIREMENTS:
- Keep content VERY brief - this is a title/intro slide
- Create ONE compelling headline (use # H1 heading)
- Optionally add ONE short subtitle or tagline (use ## H2)
- At most 2-3 bullet points if absolutely necessary
- Total word count should be under 50 words
- If there's a key image, select it for background use
- Focus on impact, not details
""",
            "documentary": """
LAYOUT: Documentary (Full Content)
FORMAT REQUIREMENTS:
- This is the most content-rich layout, but still keep it under 200 words
- Create narrative content with 2-3 short paragraphs
- Use proper heading hierarchy (## for sections, ### for subsections)
- Use bullet lists for procedures or key points (5-7 bullets max)
- Can include 1-2 images/diagrams inline
- Content must still fit on ONE slide - be concise
- Include safety callouts where relevant
""",
            "split": """
LAYOUT: Split (Two Columns) - Text + Image or Text + Text
FORMAT REQUIREMENTS:
- CRITICAL: Keep content VERY BRIEF - this must fit on ONE slide with two columns
- MAXIMUM 100 words total (about 50 words per column)
- Left column: 3-5 bullet points MAX, or 1-2 short paragraphs
- Right column: typically an image placeholder {{asset_id}} or brief supporting text
- Use a horizontal rule (---) to separate content for the two columns
- DO NOT write "Left Column" or "Right Column" as visible headings
- Prioritize KEY POINTS only - omit details that can be covered verbally
- Example structure:
  Brief intro sentence.
  - Key point 1
  - Key point 2
  - Key point 3
  ---
  {{image_asset_id}}
  Caption for the image.
""",
            "grid": """
LAYOUT: Grid (2x2 or Multi-Image)
FORMAT REQUIREMENTS:
- Structure content as 3-4 SHORT distinct sections
- DO NOT write "Slot 1", "Slot 2" etc as visible headings
- Use horizontal rules (---) to separate each grid item
- Each section should have: a brief topic + 1-2 sentences OR an image reference
- Keep each section under 30 words
- Great for comparing items, showing variations, or step sequences
- Select up to 4 images if available
""",
            "content_caption": """
LAYOUT: Content with Caption (Image Focus)
FORMAT REQUIREMENTS:
- This layout features ONE dominant image
- Select the MOST important/relevant image as the main visual
- Write a concise caption (1-2 sentences) for ## Caption section  
- Add brief supporting text (2-3 bullet points max) for ## Content section
- Total text should be under 75 words
- The image is the star - text is supplementary
""",
            "table": """
LAYOUT: Table/Data
FORMAT REQUIREMENTS:
- Present information in markdown table format where appropriate
- Use | Column1 | Column2 | format for tables
- If no tabular data, structure as key-value pairs
- Keep explanatory text minimal
- Focus on structured, scannable data presentation
""",
            "blank": """
LAYOUT: Blank/Flexible
FORMAT REQUIREMENTS:
- Use your best judgment for content structure
- Keep it reasonably concise
- Default to documentary-style if unclear
"""
        }
        
        return guidance.get(layout, guidance["documentary"])
