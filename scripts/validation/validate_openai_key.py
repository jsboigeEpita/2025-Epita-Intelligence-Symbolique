import os
import sys
from pathlib import Path
from openai import OpenAI
from dotenv import load_dotenv

# Racine du dépôt sur le chemin d'import, ancrée à ce fichier (#2708) : le
# défaut de modèle vient du paquet, et le script ne dépend d'aucun dossier
# courant.
_REPO_ROOT = Path(__file__).resolve().parents[2]
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from argumentation_analysis.config.settings import DEFAULT_CHAT_MODEL_ID


def validate_key():
    # Charger les variables d'environnement depuis le .env à la racine du
    # dépôt, par chemin ancré à ce fichier (#2708) : pas de marche.
    load_dotenv(Path(__file__).resolve().parents[2] / ".env")

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        print(
            "❌ ERREUR : La variable d'environnement OPENAI_API_KEY n'est pas définie."
        )
        return

    print(f"🔑 Clé API trouvée, commençant par : {api_key[:4]}...")

    try:
        client = OpenAI(api_key=api_key)
        models = client.models.list()
        print("✅ Connexion réussie à l'API OpenAI.")
        print(
            f"🤖 Modèle {DEFAULT_CHAT_MODEL_ID} trouvé : "
            f"{DEFAULT_CHAT_MODEL_ID in [m.id for m in models.data]}"
        )
    except Exception as e:
        print(f"❌ ERREUR : Échec de la connexion à l'API OpenAI : {e}")


if __name__ == "__main__":
    validate_key()
