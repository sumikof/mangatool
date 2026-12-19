from functools import wraps
from pathlib import Path
from typing import Literal
from .core import Project, json_read, SCHEMA_DIR, MangaError, safe_path
from .render import render
from . import operations
from .layout import make_layout

def _structured_errors(function):
    @wraps(function)
    def call(*args, **kwargs):
        try:
            return function(*args, **kwargs)
        except (MangaError, OSError, ValueError) as exc:
            return {"ok": False, "error": {"code": type(exc).__name__, "message": str(exc),
                                           "issues": getattr(exc, "issues", None) or []}}
    return call


def serve(root: Path):
    try:
        from mcp.server.fastmcp import FastMCP, Image as MCPImage
    except ImportError as exc:
        raise MangaError("Install the optional MCP dependency: pip install -e '.[mcp]'") from exc
    root=root.resolve()
    mcp=FastMCP("MangaForge", instructions="Generate art panel-by-panel. Edit JSON for page and dialogue. Validate, request pending jobs, register and promote candidates using generation, render, review_page and publish. Use draft for layout review only. All page coordinates are normalized [0,1].")
    @mcp.tool()
    def create_layout(rows: list[int], margin: float=.055, gutter: float=.025, row_weights: list[float] | None=None, column_weights: list[list[float]] | None=None) -> dict:
        """Mechanically generate normalized panel rectangles: top-to-bottom rows, right-to-left within each row. Weights control panel sizes."""
        return make_layout(rows,margin,gutter,row_weights,column_weights)
    @mcp.tool()
    def get_schema(kind: str) -> dict:
        """Return the exact JSON Schema for either 'project' or 'page'."""
        if kind not in ("project","page"): raise ValueError("kind must be project or page")
        return json_read(SCHEMA_DIR/f"{kind}.schema.json")
    @mcp.tool()
    def get_project() -> dict:
        """Get current project metadata and page source data."""
        p=Project(root)
        return p.snapshot()
    @mcp.tool()
    def get_page(page_id: str) -> dict:
        """Read a page and its revision token before editing."""
        return Project(root).snapshot(page_id)
    @mcp.tool()
    def production_status(page_id: str | None = None, query: str = "", state: str | None = None, character: str | None = None) -> dict:
        """Find panel/overlay IDs and page revisions by substring of ID, scene, character ID, direction, speaker, shot or dialogue. Filter by ready, missing, stale, modified, untracked or blocked. Use character for exact cast ID. Counts cover matches only."""
        return operations.production_status(Project(root), page_id, query, state, character)
    @mcp.tool()
    @_structured_errors
    def editorial_flow(page_id: str | None = None, panel_id: str | None = None, sheet: bool = False) -> dict:
        """Inspect reading order, dialogue and ready-art ink/edge fractions. Set panel_id with page_id for adjacent beats, even across pages. Totals cover matches only. sheet saves a draft contact sheet (right to left) in preview/."""
        from .flow import editorial_flow as inspect
        return inspect(Project(root), page_id, panel_id, sheet)
    @mcp.tool()
    @_structured_errors
    def patch_page(page_id: str, edits: list[dict], expected_revision: str, dry_run: bool = False) -> dict:
        """Update one page with its current revision. Example edits [{"panel_id":"b","overlay_id":"s1","set":{"text":"待て。"}},{"panel_id":"a","set":{"art":{"shot":"Wide"}}}]. Panel art and direction fields merge. Arrays replace. Dry run returns proposed revision and art_changed IDs without writing. Apply with original revision."""
        return operations.patch_page(Project(root), page_id, edits, expected_revision, dry_run)
    @mcp.tool()
    def put_page(page: dict, expected_revision: str | None=None) -> dict:
        """Create a new page or update an existing page with its revision token. Reject invalid layouts."""
        return Project(root).put_page(page,expected_revision)
    @mcp.tool()
    def put_project(project: dict, expected_revision: str) -> dict:
        """Update the shared character and style bible or reorder pages using a revision token."""
        return Project(root).put_project(project,expected_revision)
    @mcp.tool()
    def validate_project(page_id: str | None=None, require_assets: bool=False) -> dict:
        """Check layout boundaries, overlaps, reading order, artwork status, references and text fitting."""
        return Project(root).validate(page_id,require_assets)
    @mcp.tool()
    def list_art_jobs(page_id: str | None=None, all_jobs: bool=False) -> dict:
        """List pending panel artwork requests, generator-neutral prompts, reference files, aspect ratios and job hashes."""
        return Project(root).jobs(page_id,all_jobs)
    @mcp.tool()
    def attach_artwork(page_id: str, panel_id: str, image_path: str, expected_hash: str, replace_sha256: str | None=None) -> dict:
        """Import artwork from a project-relative image path (e.g. incoming/a.png), checking the job hash. To replace, review and pass current asset_sha256 as replace_sha256."""
        return Project(root).attach(page_id,panel_id,safe_path(root,image_path),expected_hash,replace_sha256)
    @mcp.tool()
    @_structured_errors
    def generation(request: dict) -> dict:
        """Manage artwork candidates. Send {"action":"list"} to inspect. For action register include page_id, panel_id, expected_hash from list_art_jobs, and project-relative source. For compare include candidate_id to get a draft PNG path (left current, right candidate, no promotion). For promote include candidate_id and current replace_sha256 if replacing artwork. For generate include targets [{page_id,panel_id,expected_hash}], budget_cents and unit_cents. Preview costs with dry_run=true. Optional workers, retries, variant."""
        from .generation import generation as run
        return run(Project(root), request)
    @mcp.tool()
    @_structured_errors
    def review_page(page_id: str, action: Literal["status", "request_changes", "approve", "unlock"] = "status",
                    expected_revision: str | None = None, findings: list[dict] | None = None,
                    source: str | None = None, reviewer: str | None = None) -> dict:
        """Read review status before making changes. Supply its revision as expected_revision and a reviewer name for all changes. Source is a project-relative manuscript path. After inspecting the page and manuscript, request_changes with findings [{target:"p001/a",severity:"major",evidence:"...",proposed_fix:"..."}] or approve. Severity accepts critical/major/minor or error/warning. Use fix or proposed_fix. Optional category, reader_impact, root_cause, cause_basis (hypothesis/verified), regeneration_required (bool), status (open/resolved). Only unlock with explicit permission."""
        from .review import review
        return review(Project(root), page_id, action, expected_revision=expected_revision,
                      findings=findings, source=source, reviewer=reviewer)
    @mcp.tool()
    @_structured_errors
    def publish(bleed_mm: float = 3, marks_mm: float = 5) -> dict:
        """Export reviewed pages to output/print after validation. Bleed and crop mark dimensions are in millimeters. Check review_page on each page before publishing."""
        from .publication import publish as export
        return export(Project(root), bleed_mm=bleed_mm, marks_mm=marks_mm)
    @mcp.tool()
    def render_pages(page_id: str | None=None, draft: bool=False, layers: bool=False, pdf: bool=False) -> dict:
        """Compose pages with artwork and mechanical Japanese text, balloons and panel borders. Draft permits missing or stale art."""
        return render(Project(root),page_id,draft,layers,pdf)
    @mcp.tool()
    def preview_page(page_id: str, draft: bool=True):
        """Render and return a page image directly for a vision-capable agent to review."""
        from io import BytesIO
        from PIL import Image
        result=render(Project(root),page_id,draft,preview=True)
        path=safe_path(root,result["pages"][0]["path"])
        with Image.open(path) as im:
            im.thumbnail((1100,1550),Image.Resampling.LANCZOS)
            buf=BytesIO()
            im.save(buf,format="PNG")
        return MCPImage(data=buf.getvalue(),format="png")
    mcp.run(transport="stdio")
