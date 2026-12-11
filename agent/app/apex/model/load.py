from strands.models.bedrock import BedrockModel

DEFAULT_MODEL_ID = "global.anthropic.claude-sonnet-5-5"


def load_model(model_id: str | None = None) -> BedrockModel:
    """Get Bedrock model client using IAM credentials. Each agent passes its
    own `model_id` (declared next to its own prompt/tools) so per-agent model
    choice stays visible at the call site instead of a central mapping file —
    omitting it keeps today's shared default for any call site left untouched."""
    return BedrockModel(model_id=model_id or DEFAULT_MODEL_ID)
