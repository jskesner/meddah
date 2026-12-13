---
id: tool_proposal
version: 1.0.0
required_variables:
  - actor_id
  - player_input
  - micro_prompt
max_tokens: 4096
output_schema_name: AiGmProposalEnvelope
section_weights:
  scene: 0.40
  canonical_facts: 0.25
  memory: 0.20
  rules: 0.15
model_overrides:
  qwen2.5: "Emit only valid JSON matching AiGmProposalEnvelope. Never invent action_ids or entity_ids."
---
{{micro_prompt}}

Active Actor: {{actor_id}}
Player Input: {{player_input}}

Propose structured ruleset tool calls and accompanying narration strictly grounded in the legal actions and entities above.
