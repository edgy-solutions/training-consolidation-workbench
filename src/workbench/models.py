from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any


class ConceptNode(BaseModel):
    name: str
    domain: str
    salience: Optional[float] = None


class SourceSlide(BaseModel):
    id: str             # {doc_uuid}_{page_index}
    s3_url: str         # Presigned URL
    text_preview: str
    concepts: List[ConceptNode]
    elements: Optional[List[Dict[str, Any]]] = None
    number: Optional[int] = None         # position in the deck
    course_id: Optional[str] = None
    course_title: Optional[str] = None   # same name the course tree shows


class UnplacedSlide(BaseModel):
    """A slide parked on the unassigned section, with the section the generator suggests for it and why"""
    slide_id: str
    section_id: Optional[str] = None
    section_title: Optional[str] = None
    kind: str
    reason: str


class DismissedSlide(BaseModel):
    """A slide the user dismissed from the unassigned section, kept so the dismissal can be undone"""
    slide_id: str
    user: Optional[str] = None
    at: Optional[str] = None
    section_title: Optional[str] = None
    reason: str


class TargetDraftNode(BaseModel):
    id: str             # UUID
    title: str
    parent_id: Optional[str] = None
    source_refs: List[str] = [] # List of SourceSlide IDs mapped to this node
    status: str         # "empty", "suggestion", "draft", "complete"
    content_markdown: Optional[str] = None
    
    # Fields for suggestion workflow
    is_suggestion: bool = False
    is_placeholder: bool = False # Flag for "NO_SOURCE_DATA" sections
    is_unassigned: bool = False # Flag for "Unassigned / For Review" section
    section_type: Optional[str] = None # Template section type (introduction, mandatory_safety, technical, mandatory_assessment)
    role: Optional[str] = None # In /draft/list: "owner" or "reviewer" (reviewers read, never write)
    rationale: Optional[str] = None  # AI-generated rationale for this section
    suggested_source_ids: List[str] = []  # Slide IDs suggested by AI
    also_relevant_ids: List[str] = []  # Slides whose primary home is another section, strongest first
    slides_synthesized: Optional[int] = None  # slides the last synthesis was sent
    slides_left_out: int = 0  # slides the last synthesis was not sent (last in the section's order); they stay in the section
    unplaced: List[UnplacedSlide] = []  # unassigned section only: a suggested home and reason per slide still on it
    dismissed: List[DismissedSlide] = []  # unassigned section only: slides dismissed from it, newest first
    split_candidate: bool = False  # more slides than one synthesis call is sent (WB_SYNTHESIS_SLIDE_CAP)
    synthesis_slide_cap: Optional[int] = None  # the most source slides one synthesis call is sent
    
    # Layout Control
    target_layout: str = "documentary"  # Default layout
    suggested_layout: Optional[str] = None # Derived from source slides
    
    order: Optional[int] = 0 # Display order
    level: Optional[int] = 0 # Hierarchy level: 0 = top-level, 1+ = subsection
    created_at: Optional[Any] = None # Creation timestamp

    # Slide plans: the slides the section is paginated into (workbench.slide_plans.plans_view)
    slide_plans: Optional[Dict[str, Any]] = None
    slide_target: Optional[int] = None  # null = one output slide per source slide, up to synthesis_slide_cap


class SynthesisRequest(BaseModel):
    target_node_id: str
    tone_instruction: str


class SearchRequest(BaseModel):
    query: Optional[str] = None
    filters: Dict[str, Any] = {} # domain, origin, intent, type


class GenerateSkeletonRequest(BaseModel):
    """Request to generate a consolidated curriculum skeleton"""
    source_ids: List[str] = Field(
        description="List of Section or Course IDs to merge into curriculum"
    )


class SuggestedSlide(BaseModel):
    """A slide suggested as source material for a target section"""
    slide_id: str
    text_preview: str


class TargetSectionResponse(BaseModel):
    """A section in the generated curriculum"""
    title: str
    rationale: str
    key_concepts: List[str]
    suggested_slides: List[SuggestedSlide]


class GenerateSkeletonResponse(BaseModel):
    """Response from curriculum generation"""
    project_id: str
    sections: List[TargetSectionResponse]


class SkeletonRequest(BaseModel):
    """Request to generate a curriculum skeleton for a new project"""
    title: str = Field(description="Title for the new curriculum project")
    domain: Optional[str] = Field(None, description="Engineering domain/discipline")
    selected_source_ids: List[str] = Field(description="Source section/course IDs to merge")
    master_course_id: Optional[str] = Field(None, description="If provided, use this course's outline as the master structure")
    template_name: Optional[str] = Field("standard", description="Template to use for curriculum generation")


class RenderRequest(BaseModel):
    project_id: str
    format: str = "pptx" # "pptx" or "typ"
    template_name: Optional[str] = "standin"
    render_anyway_reason: Optional[str] = Field(None, max_length=500)

class ProjectTreeResponse(BaseModel):
    """Full project tree structure with all nodes"""
    project_id: str
    title: str
    status: str
    nodes: List[TargetDraftNode]
