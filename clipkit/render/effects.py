"""Per-layer effects, applied to a source or camera layer before the layout composes it.

A clip lists them as {"type": "<name>", "on": "source" | "camera", ...params}.
An effect receives the Graph, the layer dict and its params, and returns the new
stream label (it may also change layer["w"]/["h"]). Example for a future zoom:

    @effect("zoom")
    def zoom(g, layer, p):
        return g.add(layer["label"], f"zoompan=...")
"""
EFFECTS = {}


def effect(name):
    def deco(fn):
        EFFECTS[name] = fn
        return fn
    return deco


def apply_effects(g, clip):
    for fx in clip.get("effects", []):
        fn = EFFECTS.get(fx["type"])
        if fn is None:
            raise ValueError(f"{clip['id']}: unknown effect '{fx['type']}' (available: {sorted(EFFECTS) or 'none'})")
        role = fx.get("on", "source")
        if role not in g.layers:
            raise ValueError(f"{clip['id']}: effect '{fx['type']}' targets missing layer '{role}'")
        layer = g.layers[role]
        layer["label"] = fn(g, layer, fx)
