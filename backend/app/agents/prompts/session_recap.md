---
id: session_recap
version: 1.0.0
required_variables:
  - episode_title
  - deed_bullets
  - active_quests
max_tokens: 1536
output_schema_name: session_recap_text
section_weights:
  scene: 0.40
  canonical_facts: 0.25
  memory: 0.20
  rules: 0.15
model_overrides: {}
---
Title: {{episode_title}}
Key Deeds: {{deed_bullets}}
Active Quests: {{active_quests}}

Summarize the session chronologically as a spoiler-safe "Previously On..." recap.
