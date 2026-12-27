from . import android, assistant, companion, editor, extensions, legacy, network, onboarding, preferences, push, streamdeck, videos, vision, vision_profiles, hosting

TABLES = [part.routes for part in (preferences, android, assistant, companion, legacy, extensions, network, onboarding, editor, push, streamdeck, videos, vision, vision_profiles, hosting)]
