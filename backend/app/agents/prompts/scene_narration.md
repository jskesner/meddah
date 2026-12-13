---
id: scene_narration
version: 1.0.0
required_variables:
  - scene_stamp
  - setting_stamp
  - room_name
  - room_description
  - visible_entities
max_tokens: 1024
output_schema_name: narration_text
section_weights:
  scene: 0.40
  canonical_facts: 0.25
  memory: 0.20
  rules: 0.15
model_overrides:
  qwen2.5: "Respond strictly in concise second-person sensory prose grounded in the room context."
---
{{scene_stamp}}
{{setting_stamp}}
Location: {{room_name}}
Summary: {{room_description}}
Entities Present: {{visible_entities}}

Narrate the sensory atmosphere faithfully without altering game mechanics or inventing unmentioned entities.
