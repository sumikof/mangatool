"""Resolve the visual subset of the production bible used by one panel."""

_DENSITY = {
    "sparse": "Use clear silhouettes, broad negative space and only essential marks. Omit incidental textures.",
    "balanced": "Detail the subject selectively. Simplify secondary forms and distant textures.",
    "dense": "Develop setting and material detail around the focal point. Retain quiet shapes for contrast.",
}


def direction_prompt(direction):
    """Only visible instructions, in fixed order. Keep editorial purpose private."""
    lines = []
    if "density" in direction:
        lines.append("DETAIL: " + _DENSITY[direction["density"]])
    for key in ("eyeline", "acting", "omit"):
        if key in direction:
            lines.append(f"{key.upper()}: {direction[key]}")
    return "\n".join(lines)


def scene_states(story, sid):
    """Explicit ancestry only. Never infer a predecessor from page/file order."""
    from .core import MangaError
    scenes = story.get("scenes", {})
    lineage = []
    seen = set()
    while sid is not None:
        if sid in seen:
            raise MangaError(f"Cycle in scene inheritance at {sid}. Remove the circular link.")
        if sid not in scenes:
            raise MangaError(f"Unknown predecessor {sid}. Correct scene.inherits.")
        seen.add(sid)
        scene = scenes[sid]
        lineage.append(scene.get("states", {}))
        sid = scene.get("inherits")
    merged = {}
    for states in reversed(lineage):
        for character, fields in states.items():
            merged.setdefault(character, {}).update(fields)
    return merged


def continuity_errors(data):
    """Check the complete story graph, even scenes without storyboard panels."""
    from .core import MangaError
    story = data.get("continuity", {})
    issues = []

    def check(path, collection, key):
        catalog = data if collection == "characters" else story
        if key not in catalog.get(collection, {}):
            issues.append({
                "severity": "error",
                "code": "CONTINUITY_REFERENCE",
                "location": "project.json:continuity/" + path,
                "message": f"Unknown {collection} ID {key!r}. Define it in {collection} or fix the reference.",
            })

    for eid, episode in story.get("episodes", {}).items():
        check(f"episodes/{eid}/chapter_id", "chapters", episode["chapter_id"])
    for sid, scene in story.get("scenes", {}).items():
        base = f"scenes/{sid}"
        if "inherits" in scene:
            try:
                scene_states(story, sid)
            except MangaError as exc:
                issues.append({"severity": "error", "code": "SCENE_INHERITANCE",
                               "location": f"project.json:continuity/{base}/inherits", "message": str(exc)})
        check(f"{base}/episode_id", "episodes", scene["episode_id"])
        check(f"{base}/location_id", "locations", scene["location_id"])
        for cid, state in scene.get("states", {}).items():
            path = f"{base}/states/{cid}"
            check(path, "characters", cid)
            if "outfit_id" in state:
                check(f"{path}/outfit_id", "outfits", state["outfit_id"])
            for index, pid in enumerate(state.get("props", [])):
                check(f"{path}/props/{index}", "props", pid)
    return issues


def job_context(data, art):
    """Return prompt data and extra image paths in reproducible order.

    Story titles, off-screen cast, and alternate views are editorial dependencies
    only. Omitting them also preserves legacy prompts for panels without bindings.
    """
    from .core import MangaError

    story = data.get("continuity", {})
    context = {}
    refs = []

    def resolve(collection, key):
        if key not in story.get(collection, {}):
            raise MangaError(f"Unknown {collection} ID {key!r}. Define it in continuity.{collection}.")
        value = story[collection][key]
        if isinstance(value, dict):
            refs.extend(value.get("references", []))
        return value

    visible_props = set(art.get("props", []))
    if "scene_id" in art:
        scene = resolve("scenes", art["scene_id"])
        context["location"] = resolve("locations", scene["location_id"])
        context["time"] = scene["time"]
        states = scene_states(story, art["scene_id"])
        for cid in art["characters"]:
            if cid not in states:
                continue
            state = states[cid]
            context.setdefault("states", {})[cid] = state
            visible_props.update(state.get("props", []))
            if "outfit_id" in state:
                oid = state["outfit_id"]
                context.setdefault("outfits", {})[oid] = resolve("outfits", oid)

    for pid in sorted(visible_props):
        context.setdefault("props", {})[pid] = resolve("props", pid)

    for cid, view in sorted(art.get("views", {}).items()):
        if cid not in art["characters"]:
            raise MangaError(f"View requested for {cid!r} outside art.characters. Remove it or add the character.")
        views = data["characters"].get(cid, {}).get("views", {})
        if view not in views:
            raise MangaError(f"Unknown view {view!r} for {cid!r}. Define it in characters.{cid}.views.")
        context.setdefault("views", {})[cid] = {view: views[view]}
        refs.extend(views[view])

    return context, refs
