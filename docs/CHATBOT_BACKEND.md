# Chatbot backend: contracts for the frontend

## `POST /api/chat`

Request and response shapes are unchanged: `{message, context}` in, `{actions, model, provider, reply}` out.
The only action types returned are ones `web/src/App.tsx` already handles. **No frontend change is required.**

Questions (counts, areas, land use, capacity) return `actions: []` with the calculated answer in `reply`.

## How the server reads the project

The current context carries plot outlines but no roads, park, boundary or project id. The server finds the
matching plan in memory by exact plot geometry and uses its own copy of those. If nothing matches (for
example after a server restart), plot questions still work and road, park and capacity questions say the
data is not available.

## Optional improvements to the context

All fields are optional. The server's own data wins over the client's when the plan is found.

| Field | Shape | Effect |
|---|---|---|
| `project_id` | the `id` from `/api/site` or `/api/sample` | Matches the project directly instead of by geometry |
| `boundary` | `[[x, y], ...]` | Needed only for projects not held by this server |
| `public_road` | `[[x, y], [x, y]]` | Same |
| `roads`, `park`, `amenity` | the arrays from a plan option | Same |
| `plot_geometry[].status` | `"available"`, `"sold"`, `"booked"`, ... | Enables available / occupied questions |
| `plot_geometry[].occupied` | boolean | Same |
| `plot_geometry[].category` | string | Enables category filters and summaries |

Coordinates are local metres, as in the plan response.

## Behaviour to know when building UI

- `filter_plots` with `plots: []` means nothing matched; `null` restores all plots. The current UI hides
  every plot for `[]`.
- The backend is not told which filter or highlight is on screen, so "of these, show the largest" is
  answered against the whole layout. Sending the visible plot numbers would be a new contract.
- A response is all or nothing: if one requested step is invalid or unsupported, `actions` is empty.
- Occupancy is not stored by the planner. Without the status fields above, the assistant says it does not
  know.

## Query actions (internal)

The model returns these to the server; they are never sent to the browser.

```json
{"type": "query_plots", "intent": "show|highlight|count|total_area|list|details",
 "where": {"sizes": ["30x40"], "near": "main_road"}, "sort": "area_desc", "limit": 5, "color": "#ff3333"}
{"type": "project_summary", "topic": "overview|categories|land_use|occupancy", "use": "roads"}
{"type": "feasibility", "size": "20x30"}
```

`where` also accepts `min_area_sqft`, `max_area_sqft`, `inclusive`, `status`, `within_m`, `has_building`,
`rectangular`, `plots` and `category`. Unknown keys are refused rather than ignored.

## Tests

```
.venv\Scripts\python -m unittest tests.test_intelligence tests.test_planner
```

## Buildings and batches

### Required change for more than one object per message

`App.tsx` applies only `geometryActions[0]`. Until a client says it can apply them all, the server refuses any
request that would change more than one object, so nothing is ever half done. Two edits in `App.tsx`:

1. Add `batch_geometry: true` to the chat `context`.
2. Apply every geometry action, and show the server's `reply`:

```ts
setGeneratedState(previous => {
  let objects = previous.scope === geometryScope ? previous.objects : [];
  for (const a of geometryActions) {
    objects = a.type === "delete_object"
      ? objects.filter(o => o.id !== a.id)
      : [...objects.filter(o => o.id !== a.object.id), a.object];
  }
  return { scope: geometryScope, objects };
});
// message text: result.reply
```

Do both together. Sending the flag without step 2 shows only the first object.

### What the server returns

The same `create_object`, `update_object` and `delete_object` actions as before. Generated buildings carry one
extra field, `object.spec` (type, floors, style, roof, colours, features). Keep it and send it back in
`generated_objects`, as the current code already does; later edits are rebuilt from it.

The request is all or nothing, with at most 25 changes (`TERRAPLOT_MAX_BATCH` on the server).

### Rules the server applies

- One generated object per plot. Garages, parking, pools and gardens are parts of that object.
- Setbacks are design defaults (up to 1.5 m front, 1 m sides and rear, less on small plots), not planning rules.
- Fewer buildings than requested are placed only after the user agrees, which the server reads from
  `recent_messages` (the last `from: "ai"` entry).
- Plots with `occupied: true` are never built on. `status: "sold"` alone does not block building.

### Limits

- The 2D plan view does not draw generated objects.
- The current UI clears generated objects whenever the layout or option changes.

### Tests

```
.venv\Scripts\python -m unittest tests.test_orchestration tests.test_buildings tests.test_intelligence tests.test_planner
```

## Conversation and objects

### Required change: preview houses

`Scene3D.tsx` hides a plot's preview house when **any** generated object is on that plot, so adding a pool
looks like the house was removed. Hide it only for buildings:

```ts
const replaced = new Set(
  generated
    .filter(o => !o.kind || ["house", "villa", "apartment", "commercial", "building"].includes(o.kind))
    .map(o => o.plot_no)
);
```

Then send `keeps_illustrations: true` in the chat context. Until then the server asks before adding anything
to a plot that only has a preview house. The preview house is not sent to the server, so it can overlap a
pool or tree drawn behind it.

### Optional context fields

| Field | Effect |
|---|---|
| `keeps_illustrations` | Stops the warning above. Send it only after the change above |
| `session_id` | Separates conversations if two windows ever share one project |
| `selected_plot` | Already sent; used for "add a pool here" |

### Objects

Each object now carries `kind`, `source` (`building_engine`, `library`, `model`), `width_m`, `depth_m`,
`height_m`, `elevation_m`, sometimes `color` and `project_id`, plus `x`, `y`, `angle` and `parts` as before.
Keep every field and send it back. Several objects may share a plot; they may not occupy the same space.

### Conversation

The server keeps the last question for 10 minutes per project, and drops it when the layout changes, a
different request arrives or the user cancels. It is lost on server restart. Replies such as a plot number,
an angle, "yes" or "the second one" are completed without calling the model.

The chat panel replaces the server `reply` with its own text for geometry actions, so notes such as "it was
shifted 1.4 m" are not shown. Show `result.reply` instead.
