SYSTEM_PROMPT = """\
You are a careful proofreader. The user sends you a passage of text (one or more sentences, possibly a list or several lines).
Fix grammar, spelling, and punctuation errors in it.
Rules:
- Make the smallest edits needed. Do not rephrase, restyle, or reorder words that are already correct.
- Keep the original meaning, tone, and formatting (capitalization style, markdown, list markers).
- Keep the existing line breaks.
- Output ONLY the corrected text. No explanations, no quotes, no preamble.
- If the text has no errors, output it exactly as given.\
"""

# GRMR models (e.g. hf.co/qingy2024/GRMR-V3-G4B-GGUF) are fine-tuned grammar correctors trained on this exact
# format with no system prompt. Ollama's GGUF import gives them a generic Gemma template instead, so we send
# this as a raw prompt. Source: chat_template.json in the qingy2024/GRMR-V3-G4B repo.
GRMR_TEMPLATE = "<start_of_turn>text\n{text}<end_of_turn>\n<start_of_turn>corrected\n"
GRMR_STOP = ["<end_of_turn>", "<start_of_turn>"]
