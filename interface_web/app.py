#!/usr/bin/env python3
"""
Interface Web pour l'Analyse Argumentative EPITA (Version Starlette — Frontend Proxy)
=====================================================================================

Application Starlette servant de **frontend-only proxy** vers le backend FastAPI.
- Sert l'application React (build static) sur `/`
- Proxy les requetes `/api/*` vers le backend FastAPI
- Ne contient aucune logique metier (ServiceManager, NLP, JVM)

Architecture (issue #844):
  Navigateur -> Starlette(:5003) -> React SPA (static)
                                -> /api/* -> FastAPI(:8095)

Limitations:
  - WebSocket relay NOT implemented. Clients must connect to FastAPI directly
    for WS streaming (ws://FASTAPI_HOST:FASTAPI_PORT/ws/*).

Environment Variables (two-server deployment model):
  FASTAPI_HOST     — Backend FastAPI host (default: 127.0.0.1)
  FASTAPI_PORT     — Backend FastAPI port (default: 8095)
  PORT             — Starlette proxy port (default: 5003)
  REACT_APP_BACKEND_URL — Frontend build-time API base URL for React SPA
                     (set before `npm run build` in services/web_api/)

Version: 3.1.0
Date: 2026-06-02
"""

import logging
import os
import sys
import argparse
from pathlib import Path

# Direct file execution needs the checkout root before importing sibling packages.
# Module imports through Uvicorn do not alter sys.path.
if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# --- Imports ASGI/Starlette ---
from contextlib import asynccontextmanager

import httpx
from starlette.applications import Starlette
from starlette.responses import (
    JSONResponse,
    HTMLResponse,
    StreamingResponse,
    Response,
)
from starlette.requests import Request
from starlette.staticfiles import StaticFiles
from starlette.routing import Mount, Route
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.websockets import WebSocket, WebSocketDisconnect

from api.factory import allowed_frontend_origins
from interface_web import frontend_build

# --- Configuration du Logging ---
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] [StarletteProxy] %(message)s",
    datefmt="%H:%M:%S",
)
logger = logging.getLogger(__name__)

# --- Configuration des chemins ---
PROJECT_ROOT = Path(__file__).resolve().parent.parent
FRONTEND_DIR = PROJECT_ROOT / "services" / "web_api" / "interface-web-argumentative"
STATIC_FILES_DIR = FRONTEND_DIR / "build"
FRONTEND_SRC_DIR = FRONTEND_DIR / "src"

# --- Configuration du proxy FastAPI ---
FASTAPI_HOST = os.environ.get("FASTAPI_HOST", "127.0.0.1")
FASTAPI_PORT = int(os.environ.get("FASTAPI_PORT", "8095"))
FASTAPI_BASE_URL = f"http://{FASTAPI_HOST}:{FASTAPI_PORT}"

# Attente maximale du relais sur la reponse du backend. Le relais attend plus
# longtemps que l'app React, et c'est le delai de l'app qui decide : a 30 s, il
# repondait 504 pendant que le backend travaillait encore (#2548).
# La plus longue attente de l'app redevient FALLACY_TIMEOUT_MS (src/services/
# api.js) : 180 s pour la detection de sophismes, d'ou les 185 s. Le rapport
# lisible du workflow `spectacular` n'occupe plus une requete (#4319) : la
# page demande la course, recoit son identifiant, puis interroge son etat par
# des requetes ordinaires (30 s) ; la course va son temps cote backend (2 985 s
# sur une course enregistree le 29/12, modele local), et le relais n'a plus a
# la couvrir.
# Garde : tests/unit/webapp/test_e2e_frontend_fixture_2548.py, qui lit toutes
# les constantes *_TIMEOUT_MS de src/services/ et redevient rouge si le relais
# ne les depasse pas toutes.
PROXY_READ_TIMEOUT_SECONDS = 185.0


# ==============================================================================
# CYCLE DE VIE DE L'APPLICATION (LIFESPAN)
# ==============================================================================


@asynccontextmanager
async def lifespan(app: Starlette):
    """
    Gestionnaire de cycle de vie. Cree le client HTTP pour le proxy FastAPI.
    Pas de ServiceManager, pas de NLP, pas de JVM — juste un proxy.
    """
    logger.info(f"LIFESPAN: Demarrage du frontend proxy -> {FASTAPI_BASE_URL}")

    # #4399 — la page servie peut venir d'un autre siege, ou d'un autre jour :
    # le dit une fois, et sert quand meme la page.
    problems = frontend_build.build_problems(STATIC_FILES_DIR, FRONTEND_SRC_DIR)
    if problems:
        logger.warning(
            "%s",
            frontend_build.repair_message(problems, FRONTEND_DIR),
        )

    # Creer un client HTTP persistant pour le proxy
    app.state.http_client = httpx.AsyncClient(
        base_url=FASTAPI_BASE_URL,
        timeout=httpx.Timeout(PROXY_READ_TIMEOUT_SECONDS, connect=5.0),
    )

    logger.info("LIFESPAN: Proxy pret.")

    yield  # L'application s'execute ici

    logger.info("LIFESPAN: Fermeture du client proxy...")
    await app.state.http_client.aclose()
    logger.info("LIFESPAN: Nettoyage termine.")


# ==============================================================================
# PROXY VERS FASTAPI
# ==============================================================================


async def api_proxy(request: Request):
    """
    Proxy generique pour les requetes /api/* vers FastAPI.
    Transfere methode, headers, body, et retourne la reponse intacte.
    """
    client: httpx.AsyncClient = request.app.state.http_client

    # Construire le chemin cible (enlever le prefixe si necessaire)
    path = request.url.path
    query_string = str(request.url.query)

    # Determiner les headers a transferer (exclure host)
    headers = dict(request.headers)
    headers.pop("host", None)
    # Never forward a browser-supplied credential; the proxy owns this header.
    headers.pop("x-shield-token", None)
    token = os.environ.get("SHIELD_ENDPOINT_TOKEN")
    if token:
        headers["x-shield-token"] = token

    # Lire le body
    body = await request.body()

    try:
        # Transfere la requete vers FastAPI
        response = await client.request(
            method=request.method,
            url=path,
            params=dict(request.query_params) if query_string else None,
            headers=headers,
            content=body,
        )

        # Construire la reponse
        # Exclure les headers de transfert encoding qui causent des problemes
        response_headers = dict(response.headers)
        for hop_header in ("transfer-encoding", "content-encoding", "connection"):
            response_headers.pop(hop_header, None)

        return Response(
            content=response.content,
            status_code=response.status_code,
            headers=response_headers,
            media_type=response_headers.get("content-type"),
        )

    except httpx.ConnectError:
        logger.error(f"Proxy: FastAPI indisponible ({FASTAPI_BASE_URL}{path})")
        return JSONResponse(
            {
                "error": "Backend API indisponible",
                "detail": f"Impossible de joindre {FASTAPI_BASE_URL}",
            },
            status_code=502,
        )
    except httpx.TimeoutException:
        logger.error(f"Proxy: timeout vers FastAPI ({path})")
        return JSONResponse(
            {"error": "Backend API timeout"},
            status_code=504,
        )


async def ws_proxy(websocket: WebSocket):
    """
    Proxy WebSocket vers FastAPI — limitation documentee (#858).

    Le relais WS bidirectionnel n'est pas implemente car httpx ne supporte
    pas les WebSocket de maniere stable. Les clients doivent se connecter
    directement au backend FastAPI pour les flux WS.

    Cette route existe pour:
    1. Detecter les tentatives de connexion WS via le proxy
    2. Retourner une erreur explicite avec l'URL du backend a utiliser
    3. Eviter une connexion silencieusement droppee
    """
    await websocket.accept()

    path = websocket.url.path
    ws_target_url = f"ws://{FASTAPI_HOST}:{FASTAPI_PORT}{path}"

    logger.warning(
        f"WS Proxy: client attempted WS via proxy ({path}). "
        f"WS relay not supported — redirecting to {ws_target_url}"
    )

    await websocket.send_json(
        {
            "type": "ws_relay_unavailable",
            "error": "WebSocket relay not implemented via proxy",
            "detail": (
                "This proxy does not relay WebSocket connections. "
                "Connect directly to the FastAPI backend."
            ),
            "target_url": ws_target_url,
        }
    )
    await websocket.close(code=1011, reason="WS relay not supported — use backend directly")


# ==============================================================================
# ROUTES LOCALES (non-proxy)
# ==============================================================================


async def examples_endpoint(request: Request):
    """Route pour obtenir des exemples de textes d'analyse (hardcoded)."""
    examples = [
        {
            "title": "Logique Propositionnelle",
            "text": "Si il pleut, alors la route est mouillée. Il pleut. Donc la route est mouillée.",
            "type": "propositional",
        },
        {
            "title": "Argumentation Complexe",
            "text": "L'IA est une opportunite et un defi. Elle peut revolutionner la medecine, mais pose des questions ethiques.",
            "type": "unified_analysis",
        },
    ]
    return JSONResponse({"examples": examples})


async def dashboard_endpoint(request: Request):
    """Serve the unified analysis dashboard."""
    template_path = Path(__file__).parent / "templates" / "dashboard.html"
    if template_path.exists():
        return HTMLResponse(template_path.read_text(encoding="utf-8"))
    return HTMLResponse("<h1>Dashboard template not found</h1>", status_code=404)


# ==============================================================================
# CONFIGURATION DE L'APPLICATION STARLETTE
# ==============================================================================

# --- Definition des Routes ---
# Toutes les routes /api/* sont proxyees vers FastAPI.
# Seuls les fichiers statiques (React SPA) et les routes locales restent.
routes = [
    # Dashboard (local — peut aussi etre servi par FastAPI)
    Route("/dashboard", endpoint=dashboard_endpoint, methods=["GET"]),
    # Exemples hardcoded (local)
    Route("/api/examples", endpoint=examples_endpoint, methods=["GET"]),
    # Proxy pour toutes les requetes /api/* vers FastAPI
    Route("/api/{path:path}", endpoint=api_proxy, methods=["GET", "POST", "PUT", "DELETE", "PATCH"]),
    # Le Mount pour les fichiers statiques doit gerer le service de l'application React,
    # y compris la route index.html pour le chemin racine.
    Mount(
        "/",
        app=StaticFiles(directory=str(STATIC_FILES_DIR), html=True),
        name="static_assets",
    ),
]

# --- Middlewares ---
# Configuration de CORS pour autoriser les requetes cross-origin
middleware = [
    Middleware(
        CORSMiddleware,
        allow_origins=allowed_frontend_origins(),
        allow_methods=["*"],
        allow_headers=["*"],
    )
]

# --- Creation de l'Application ---
app = Starlette(debug=True, routes=routes, middleware=middleware, lifespan=lifespan)

# ==============================================================================
# POINT D'ENTREE POUR LE DEMARRAGE DIRECT
# ==============================================================================

if __name__ == "__main__":
    import uvicorn

    parser = argparse.ArgumentParser(description="Lance le serveur web Starlette (frontend proxy).")
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", 5003)),
        help="Port pour executer le serveur.",
    )
    parser.add_argument(
        "--host", type=str, default="127.0.0.1", help="Hote sur lequel ecouter."
    )
    parser.add_argument(
        "--fastapi-port",
        type=int,
        default=FASTAPI_PORT,
        help="Port du backend FastAPI.",
    )
    args = parser.parse_args()

    os.environ["FASTAPI_PORT"] = str(args.fastapi_port)
    # Uvicorn's reloader resolves interface_web.app from this working directory.
    os.chdir(PROJECT_ROOT)

    logger.info(f"Demarrage du frontend proxy sur http://{args.host}:{args.port}")
    logger.info(f"  -> Backend FastAPI: http://{FASTAPI_HOST}:{args.fastapi_port}")

    uvicorn.run(
        "interface_web.app:app",
        host=args.host,
        port=args.port,
        log_level="info",
        reload=True,
    )
