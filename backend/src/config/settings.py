import os
from dotenv import load_dotenv

load_dotenv()

# ---------------------------------------------------------------------------
# Security constants
# ---------------------------------------------------------------------------
_MIN_SECRET_KEY_LENGTH = 32


class Config:
    """Base application configuration."""
    APP_ENV = os.getenv('APP_ENV', 'development').strip().lower()
    # Base config intentionally has NO development fallback: a missing or weak
    # SECRET_KEY must fail closed in production (see validate_production).
    # The value is never printed or logged.
    SECRET_KEY = os.getenv('SECRET_KEY', '').strip()
    DEBUG = False
    BACKEND_HOST = os.getenv('BACKEND_HOST', '127.0.0.1')
    BACKEND_PORT = int(os.getenv('BACKEND_PORT', 5000))
    # Must stay aligned with the upload limit enforced by the image service and
    # the Supabase storage bucket (10 MB). See K-09.
    MAX_CONTENT_LENGTH = 10 * 1024 * 1024

    # Centralized CORS Configuration
    _cors_raw = os.getenv('CORS_ALLOWED_ORIGINS', 'http://localhost:5173,http://127.0.0.1:5173')
    CORS_ORIGINS = [origin.strip() for origin in _cors_raw.split(',') if origin.strip()]

    # Supabase Configuration
    SUPABASE_URL = os.getenv('SUPABASE_URL', '').strip()
    SUPABASE_ANON_KEY = os.getenv('SUPABASE_ANON_KEY', '').strip()
    SUPABASE_SERVICE_ROLE_KEY = os.getenv('SUPABASE_SERVICE_ROLE_KEY', '').strip()
    SUPABASE_STORAGE_BUCKET = os.getenv('SUPABASE_STORAGE_BUCKET', 'analysis-assets')
    MODEL_CHECKPOINT_PATH = os.getenv('MODEL_CHECKPOINT_PATH', '')
    MODEL_DEVICE = os.getenv('MODEL_DEVICE', 'auto')
    MODEL_INFERENCE_ENABLED = os.getenv('MODEL_INFERENCE_ENABLED', 'false').lower() == 'true'
    DOMAIN_VALIDATION_ENABLED = os.getenv('DOMAIN_VALIDATION_ENABLED', 'true').lower() == 'true'

    # LLM Domain Validation Configuration (Gemini Gate)
    LLM_VALIDATION_ENABLED = os.getenv('LLM_VALIDATION_ENABLED', 'true').lower() == 'true'
    LLM_VALIDATION_MODEL = os.getenv(
        'LLM_VALIDATION_MODEL',
        os.getenv('GEMINI_MODEL', 'gemini-3.8-flash')
    )
    # Koma-terpisah daftar model Gemini yang dicoba secara berurutan (pola LUCIT _candidate_models).
    # Default kosong = hanya gunakan LLM_VALIDATION_MODEL / GEMINI_MODEL.
    # Contoh: "gemini-3.8-flash,gemini-2.5-flash"
    LLM_VALIDATION_CANDIDATE_MODELS = os.getenv('LLM_VALIDATION_CANDIDATE_MODELS', '').strip()
    LLM_VALIDATION_MIN_CONF = float(os.getenv('LLM_VALIDATION_MIN_CONF', '0.80'))
    LLM_VALIDATION_TIMEOUT_S = float(os.getenv('LLM_VALIDATION_TIMEOUT_S', '30.0'))

    @classmethod
    def validate_production(cls) -> None:
        """Validate production-specific requirements.

        Raises RuntimeError with a clear message when the environment is
        misconfigured, preventing the application from starting with weak
        security defaults.
        """
        if cls.APP_ENV != 'production':
            return
        secret = (cls.SECRET_KEY or '').strip()
        if not secret:
            raise RuntimeError(
                "PIXEL-T production startup failed: SECRET_KEY environment variable is not set. "
                "Generate a secure key (≥ 32 random characters) and set it before starting."
            )
        if len(secret) < _MIN_SECRET_KEY_LENGTH:
            raise RuntimeError(
                f"PIXEL-T production startup failed: SECRET_KEY must be at least "
                f"{_MIN_SECRET_KEY_LENGTH} characters long. Current length: {len(secret)}. "
                "Generate a secure key (≥ 32 random characters) and set it before starting."
            )
        if getattr(cls, 'DEBUG', False):
            raise RuntimeError(
                "PIXEL-T production startup failed: DEBUG mode must not be enabled in production. "
                "Set APP_ENV=production with DEBUG=False, or ensure the production config class is used."
            )


class DevelopmentConfig(Config):
    """Development configuration."""
    DEBUG = True
    TESTING = False
    DOMAIN_VALIDATION_ENABLED = True
    LLM_VALIDATION_ENABLED = os.getenv('LLM_VALIDATION_ENABLED', 'true').lower() == 'true'
    SECRET_KEY = (
        os.getenv('SECRET_KEY', '').strip()
        or 'pixel-t-dev-secret-for-local-development-only'
    )


class TestingConfig(Config):
    """Testing configuration."""
    DEBUG = False
    TESTING = True
    APP_ENV = 'testing'
    DOMAIN_VALIDATION_ENABLED = os.getenv('DOMAIN_VALIDATION_ENABLED', 'false').lower() == 'true'
    LLM_VALIDATION_ENABLED = os.getenv('LLM_VALIDATION_ENABLED', 'false').lower() == 'true'
    SECRET_KEY = (
        os.getenv('SECRET_KEY', '').strip()
        or 'pixel-t-testing-secret-key-not-for-production'
    )


class ProductionConfig(Config):
    """Production configuration."""
    DEBUG = False
    TESTING = False
    APP_ENV = 'production'
    DOMAIN_VALIDATION_ENABLED = True
    LLM_VALIDATION_ENABLED = True


config_by_name = {
    'development': DevelopmentConfig,
    'testing': TestingConfig,
    'production': ProductionConfig,
}


def get_config():
    """Retrieve configuration based on APP_ENV (K-06: fail-fast).

    - APP_ENV unset  -> default 'development'.
    - APP_ENV value  -> normalized (strip + lowercase).
    - Unknown or empty value -> RuntimeError (no silent downgrade to dev).
    """
    raw_env = os.getenv('APP_ENV')
    if raw_env is None:
        env = 'development'
    else:
        env = raw_env.strip().lower()
    if not env:
        raise RuntimeError(
            "PIXEL-T startup failed: APP_ENV is set but empty. "
            "Expected one of: development, testing, production."
        )
    config_cls = config_by_name.get(env)
    if config_cls is None:
        raise RuntimeError(
            f"PIXEL-T startup failed: unknown APP_ENV '{env}'. "
            "Expected one of: development, testing, production."
        )
    return config_cls
