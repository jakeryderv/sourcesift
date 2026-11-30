# API reference

The web app is the main way to use SourceSift. The Python interface below is
what the web app and `ssift ask` are built on. It is small and may change before
1.0; everything not listed here is internal.

::: sourcesift
    options:
      members:
        - SourceSift
        - Session
        - SessionEvent
        - Request
        - Result
        - Reference
        - Artifact
        - News
        - Story
        - Source
        - artifact_from_answer
        - render_qmd
        - save_artifacts
        - ConversationInfo
        - Settings
        - AgentSettings
        - Limits
        - ArtifactsSettings
        - SessionsSettings
        - SourcesSettings
        - load_settings
        - SourceSiftError
        - ConfigurationError
        - InputError
        - ModelError

::: sourcesift.export
    options:
      members:
        - export_formats
        - export_artifact
