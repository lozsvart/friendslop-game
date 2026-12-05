"""The OpenAPI spec as a web page (/v1/docs), rendered by Swagger UI.

Swagger UI's script and stylesheet come from the jsDelivr CDN, pinned to one
version and checked with Subresource Integrity, so the browser refuses them if
they ever change. The page's Content-Security-Policy allows only those files and
its own small start-up script (by hash).
"""

import base64
import hashlib

SWAGGER_UI_VERSION = "5.17.14"
_CDN = f"https://cdn.jsdelivr.net/npm/swagger-ui-dist@{SWAGGER_UI_VERSION}"
_JS_INTEGRITY = "sha384-wmyclcVGX/WhUkdkATwhaK1X1JtiNrr2EoYJ+diV3vj4v6OC5yCeSu+yW13SYJep"
_CSS_INTEGRITY = "sha384-wxLW6kwyHktdDGr6Pv1zgm/VGJh99lfUbzSn6HNHBENZlCN7W602k9VkGdxuFvPn"

SPEC_URL = "/v1/openapi.json"

_START = f"""
window.onload = function () {{
  window.ui = SwaggerUIBundle({{
    url: "{SPEC_URL}",
    dom_id: "#swagger-ui",
    deepLinking: true,
    persistAuthorization: false,
    tryItOutEnabled: false
  }});
}};
"""


def _script_hash(script):
    return "sha256-" + base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()


HTML = f"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>Friendslop API</title>
  <link rel="stylesheet" href="{_CDN}/swagger-ui.css" integrity="{_CSS_INTEGRITY}" crossorigin="anonymous">
</head>
<body>
  <div id="swagger-ui"></div>
  <script src="{_CDN}/swagger-ui-bundle.js" integrity="{_JS_INTEGRITY}" crossorigin="anonymous"></script>
  <script>{_START}</script>
</body>
</html>
"""

CONTENT_SECURITY_POLICY = "; ".join(
    [
        "default-src 'none'",
        f"script-src {_CDN}/ '{_script_hash(_START)}'",
        f"style-src {_CDN}/ 'unsafe-inline'",  # Swagger UI sets some styles inline
        "img-src 'self' data:",
        "connect-src 'self'",  # the spec and "Try it out" requests go to this server only
        "base-uri 'none'",
        "form-action 'none'",
        "frame-ancestors 'none'",
    ]
)
