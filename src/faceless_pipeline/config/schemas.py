from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class RankingWeights(BaseModel):
    novelty: float = Field(ge=0, le=1)
    niche_fit: float = Field(ge=0, le=1)
    hook_strength: float = Field(ge=0, le=1)
    safety: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def weights_sum_to_one(self) -> RankingWeights:
        total = self.novelty + self.niche_fit + self.hook_strength + self.safety
        if abs(total - 1.0) > 0.02:
            raise ValueError("ranking weights must sum to 1.0")
        return self


class SeedSource(BaseModel):
    source_id: str
    title: str
    url: str
    publisher: str
    snippet: str


class SeedTopic(BaseModel):
    title: str
    hook: str
    keywords: list[str] = Field(default_factory=list)
    sources: list[SeedSource] = Field(default_factory=list)
    materials: list[str] = Field(default_factory=list)
    process_steps: list[str] = Field(default_factory=list)
    reference_id: str = ""


class NicheResearchConfig(BaseModel):
    sources: list[str]
    recency_days: int = Field(ge=1, le=90)
    ranking_weights: RankingWeights


class NicheScriptConfig(BaseModel):
    prompt: str
    tone: str
    cta: str
    mode: Literal["explainer", "cinematic_story", "cinematic_made", "reference_story"] = "explainer"


class NicheConfig(BaseModel):
    display_name: str
    description: str
    tags: list[str] = Field(default_factory=list)
    language: str = "en"
    default_style: str
    default_voice: str
    default_platforms: list[str]
    cost_mode: Literal["library_first", "balanced", "quality"] = "library_first"
    keywords: list[str]
    seed_topics: list[SeedTopic]
    forbidden_topics: list[str] = Field(default_factory=list)
    research: NicheResearchConfig
    script: NicheScriptConfig
    visual_queries: list[str] = Field(default_factory=list)
    queued_topic: str = ""
    reference_dir: str = ""


class NichesFile(BaseModel):
    schema_version: str
    niches: dict[str, NicheConfig]


class CaptionStyle(BaseModel):
    font_name: str
    font_size: int = Field(ge=24, le=120)
    primary_color: str
    outline_color: str
    outline: int = Field(ge=0, le=12)
    margin_v: int = Field(ge=40, le=600)
    alignment: int = Field(ge=1, le=9)
    spacing: float = Field(default=0, ge=0, le=8)


class StylePacing(BaseModel):
    clip_min_sec: float = Field(gt=0)
    clip_max_sec: float = Field(gt=0)
    ken_burns: bool = False

    @model_validator(mode="after")
    def min_before_max(self) -> StylePacing:
        if self.clip_min_sec > self.clip_max_sec:
            raise ValueError("clip_min_sec cannot exceed clip_max_sec")
        return self


class StyleMusic(BaseModel):
    enabled: bool = True
    volume: float = Field(ge=0, le=1)
    ducking: bool = False
    library_track: str | None = None


class StyleFinishing(BaseModel):
    grain: bool = False
    vignette: bool = False
    grade: bool = False
    ember_overlay: bool = False
    end_card: bool = False
    beat_sec: float = Field(default=0.5, gt=0, le=2)


class StylePalette(BaseModel):
    black: str = "#0B0B0B"
    white: str = "#F7F4EC"
    default_accent: str = "#C8102E"
    accents: dict[str, str] = Field(default_factory=dict)


class StyleType(BaseModel):
    setup_font: str = "Inter"
    impact_font: str = "Great Vibes"
    setup_file: str = "Inter-ExtraBold.ttf"
    impact_file: str = "GreatVibes-Regular.ttf"
    setup_size: int = Field(default=156, ge=36, le=220)
    impact_size: int = Field(default=360, ge=72, le=460)


class StyleVisualPrompts(BaseModel):
    hero: str = ""
    context: str = ""


class StyleSfx(BaseModel):
    enabled: bool = False
    library_index: str = "library/sfx/index.json"
    volume: float = Field(default=0.34, ge=0, le=1)


class StyleConfig(BaseModel):
    display_name: str
    background_color: str
    accent_color: str
    caption: CaptionStyle
    pacing: StylePacing
    music: StyleMusic
    visual_fallback_chain: list[str]
    visual_mode: Literal["broll", "labeled_diagram", "cinematic"] = "broll"
    script_mode: Literal["explainer", "cinematic_story"] = "explainer"
    edit_template: Literal["standard", "cinematic"] = "standard"
    art_direction: str = ""
    cost_cap_usd: float = Field(default=1.50, ge=0)
    higgsfield_upgrade: bool = False
    dry_run_length_sec: int | None = Field(default=None, ge=8, le=60)
    text_color: str = "#F4F1EA"
    fonts_dir: str = "assets/fonts"
    label_font: str = "Inter"
    finishing: StyleFinishing = Field(default_factory=StyleFinishing)
    palette: StylePalette = Field(default_factory=StylePalette)
    type: StyleType = Field(default_factory=StyleType)
    sfx: StyleSfx = Field(default_factory=StyleSfx)
    tags: list[str] = Field(default_factory=list)
    layouts: list[str] = Field(default_factory=list)
    motions: list[str] = Field(default_factory=list)
    visual_prompts: StyleVisualPrompts = Field(default_factory=StyleVisualPrompts)


class StylesFile(BaseModel):
    schema_version: str
    styles: dict[str, StyleConfig]


class VoiceMockConfig(BaseModel):
    words_per_minute: int = Field(ge=80, le=220)
    tone_hz: int = Field(ge=80, le=800)


class VoiceConfig(BaseModel):
    display_name: str
    provider: Literal["edge_tts", "piper", "elevenlabs", "xai_tts", "mock"]
    provider_voice_id: str
    language: str = "en"
    speaking_rate: float = Field(gt=0, le=2)
    stability: float = Field(default=0.45, ge=0, le=1)
    similarity_boost: float = Field(default=0.75, ge=0, le=1)
    piper_model: str | None = None
    mock: VoiceMockConfig


class VoicesFile(BaseModel):
    schema_version: str
    voices: dict[str, VoiceConfig]


class PlatformApiSpec(BaseModel):
    publisher: str
    privacy_default: str = "private"
    category_id: str | None = None
    made_for_kids: bool = False


class PlatformSpec(BaseModel):
    display_name: str
    status: Literal["active", "planned"]
    aspect: str
    width: int
    height: int
    max_length_sec: int = Field(gt=0)
    min_length_sec: int = Field(gt=0)
    preferred_length_sec: int = Field(gt=0)
    fps: int = Field(gt=0)
    video_codec: str
    audio_codec: str
    container: str
    max_file_size_mb: int = Field(gt=0)
    title_max_chars: int = Field(gt=0)
    description_max_chars: int = Field(gt=0)
    caption_max_chars: int = Field(gt=0)
    hashtag_limit: int = Field(ge=0)
    burned_captions: bool = True
    monetization_notes: str
    content_notes: str
    optimal_posting_windows: list[str]
    timezone_hint: str
    api: PlatformApiSpec

    @field_validator("aspect")
    @classmethod
    def aspect_has_colon(cls, value: str) -> str:
        if ":" not in value:
            raise ValueError("aspect must look like 9:16")
        return value

    @model_validator(mode="after")
    def lengths_are_ordered(self) -> PlatformSpec:
        if self.min_length_sec > self.preferred_length_sec:
            raise ValueError("min_length_sec cannot exceed preferred_length_sec")
        if self.preferred_length_sec > self.max_length_sec:
            raise ValueError("preferred_length_sec cannot exceed max_length_sec")
        if self.height <= self.width and self.aspect == "9:16":
            raise ValueError("9:16 specs must use a vertical frame")
        return self


class PlatformSpecsFile(BaseModel):
    schema_version: str
    updated: str
    platforms: dict[str, PlatformSpec]


class PlatformSecrets(BaseModel):
    client_id_env: str | None = None
    client_secret_env: str | None = None
    refresh_token_env: str | None = None
    client_key_env: str | None = None


class PlatformAccountConfig(BaseModel):
    enabled: bool
    publisher: str
    channel_label: str
    channel_name: str = ""
    channel_handle: str = ""
    privacy: str = "private"
    made_for_kids: bool = False
    category_id: str | None = None
    default_language: str = "en"
    secrets: PlatformSecrets
    hashtags: list[str] = Field(default_factory=list)
    title_template: str
    description_template: str


class ChannelCadenceConfig(BaseModel):
    max_per_day: int = Field(default=2, ge=1, le=6)


class ChannelSourceConfig(BaseModel):
    strategy: Literal["reference_story", "topic_research", "document_folder", "rss", "web", "api"]
    reference_dir: str = ""
    path: str = ""
    url: str = ""
    fixture: str = ""


class ChannelBrandingConfig(BaseModel):
    channel_name: str
    channel_handle: str = ""


class ChannelSecretsConfig(BaseModel):
    prefix: str
    fallback_unprefixed: bool = False


PositiveNumber = Annotated[float, Field(gt=0, allow_inf_nan=False)]
LanguageTag = Annotated[str, Field(pattern=r"^[A-Za-z]{2,3}(-[A-Za-z0-9]{2,8})*$")]


class StrictConfig(BaseModel):
    """Refuses unknown keys, so a misspelled limit cannot be silently dropped."""

    model_config = ConfigDict(extra="forbid")


class ContentSettingsConfig(StrictConfig):
    style: str | None = None
    voice: str | None = None
    language: LanguageTag | None = None
    profanity: Literal["none", "mild", "strong"] | None = None
    target_length_sec: PositiveNumber | None = None
    target_cost_usd: PositiveNumber | None = None


class LengthLimitsConfig(StrictConfig):
    min_length_sec: PositiveNumber | None = None
    max_length_sec: PositiveNumber | None = None


class ContentLimitsConfig(LengthLimitsConfig):
    max_cost_usd: float | None = Field(default=None, ge=0, allow_inf_nan=False)


class ContentProfileConfig(StrictConfig):
    settings: ContentSettingsConfig = Field(default_factory=ContentSettingsConfig)
    limits: ContentLimitsConfig = Field(default_factory=ContentLimitsConfig)


class ContentProfilesFile(StrictConfig):
    schema_version: str
    profiles: dict[str, dict[int, ContentProfileConfig]]


class PlatformProfileConfig(StrictConfig):
    platform: str
    settings: ContentSettingsConfig = Field(default_factory=ContentSettingsConfig)
    limits: LengthLimitsConfig = Field(default_factory=LengthLimitsConfig)


class PlatformProfilesFile(StrictConfig):
    schema_version: str
    profiles: dict[str, dict[int, PlatformProfileConfig]]


class ProfileSelectionConfig(StrictConfig):
    id: str
    version: int = Field(ge=1)


class ChannelContentConfig(StrictConfig):
    profiles: list[ProfileSelectionConfig] = Field(default_factory=list)
    language: LanguageTag | None = None
    profanity: Literal["none", "mild", "strong"] | None = None
    target_length_sec: PositiveNumber | None = None
    target_cost_usd: PositiveNumber | None = None
    min_length_sec: PositiveNumber | None = None
    max_length_sec: PositiveNumber | None = None
    platform_overrides: dict[str, ContentSettingsConfig] = Field(default_factory=dict)
    platform_profiles: dict[str, ProfileSelectionConfig] = Field(default_factory=dict)


class ChannelConfig(BaseModel):
    enabled: bool = True
    display_name: str
    handle: str = ""
    niche: str
    platforms: list[str]
    style: str
    style_variation: bool = False
    allowed_styles: list[str] = Field(default_factory=list)
    voice: str
    cost_mode: Literal["library_first", "balanced", "quality"] = "library_first"
    cost_cap_usd: float = Field(default=1.50, ge=0)
    count: int = Field(default=1, ge=1, le=6)
    cadence: ChannelCadenceConfig = Field(default_factory=ChannelCadenceConfig)
    source: ChannelSourceConfig
    branding: ChannelBrandingConfig
    secrets: ChannelSecretsConfig
    require_approval: bool = True
    content: ChannelContentConfig = Field(default_factory=ChannelContentConfig)


class ChannelsFile(BaseModel):
    schema_version: str
    channels: dict[str, ChannelConfig]


class PlatformsFile(BaseModel):
    schema_version: str
    defaults: dict[str, bool] = Field(default_factory=dict)
    accounts: dict[str, PlatformAccountConfig]


class PipelinePaths(BaseModel):
    configs: str
    prompts: str
    runs: str
    library: str
    docs: str


class PipelineRuntime(BaseModel):
    default_count: int = Field(ge=1, le=20)
    default_platforms: list[str]
    retries: int = Field(ge=1, le=8)
    retry_backoff_sec: float = Field(gt=0)
    dry_run_length_sec: int = Field(ge=4, le=30)
    log_level: str = "INFO"
    review_mode: bool = False


class CadenceConfig(BaseModel):
    max_shorts_per_day: int = Field(default=2, ge=1, le=6)
    apply_to_dry_run: bool = False


class QualityConfig(BaseModel):
    novelty_threshold: float = Field(default=0.82, ge=0.5, le=0.99)
    topic_novelty_threshold: float = Field(default=0.78, ge=0.5, le=0.99)
    fact_overlap_threshold: float = Field(default=0.18, ge=0.05, le=0.9)
    regenerate_attempts: int = Field(default=2, ge=1, le=5)
    max_clip_reuse_per_video: int = Field(default=1, ge=1, le=3)
    max_clip_reuse_across_recent_videos: int = Field(default=2, ge=1, le=10)
    recent_video_window: int = Field(default=10, ge=1, le=50)
    min_line_match_score: float = Field(default=0.34, ge=0.0, le=1.0)
    min_text_contrast: float = Field(default=3.0, ge=1.0, le=21.0)
    vision_min_subject: float = Field(default=0.7, ge=0.0, le=1.0)
    vision_min_text: float = Field(default=0.7, ge=0.0, le=1.0)
    vision_min_overall: float = Field(default=0.7, ge=0.0, le=1.0)


class LlmProviderConfig(BaseModel):
    adapter: str
    api_key_env: str
    base_url_env: str
    model_env: str
    default_base_url: str
    default_model: str


class TtsProviderConfig(BaseModel):
    default_adapter: Literal["edge_tts", "piper", "elevenlabs", "xai_tts", "mock"] = "edge_tts"
    fallback_adapters: list[str] = Field(default_factory=lambda: ["piper", "mock"])
    elevenlabs_api_key_env: str = "ELEVENLABS_API_KEY"
    piper_model_env: str = "PIPER_MODEL"


class VisualProviderConfig(BaseModel):
    pexels_api_key_env: str
    pixabay_api_key_env: str
    higgsfield_api_key_env: str
    higgsfield_base_url_env: str
    xai_api_key_env: str = "XAI_API_KEY"
    max_usd_per_video: float = Field(default=1.50, ge=0)


class ResearchProviderConfig(BaseModel):
    youtube_api_key_env: str
    reddit_user_agent: str


class PipelineProviders(BaseModel):
    llm: LlmProviderConfig
    tts: TtsProviderConfig
    visuals: VisualProviderConfig
    research: ResearchProviderConfig


class LibraryConfig(BaseModel):
    reuse_threshold: dict[str, float]
    max_clip_reuse_per_run: int = Field(ge=1)


class CostModePolicy(BaseModel):
    allow_ai_generation: bool
    prefer_stock: bool


class PipelineConfig(BaseModel):
    schema_version: str
    paths: PipelinePaths
    runtime: PipelineRuntime
    providers: PipelineProviders
    library: LibraryConfig
    cost_modes: dict[str, CostModePolicy]
    cadence: CadenceConfig = Field(default_factory=CadenceConfig)
    quality: QualityConfig = Field(default_factory=QualityConfig)
