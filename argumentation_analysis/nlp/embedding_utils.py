"""
Utilitaires pour la génération et la sauvegarde d'embeddings de texte.

Ce module fournit des fonctions pour :
    1.  `get_embeddings_for_chunks`: Générer des embeddings pour une liste de
        morceaux de texte en utilisant les modèles de la bibliothèque
        Sentence Transformers (par exemple, "all-MiniLM-L6-v2").
    2.  `save_embeddings_data`: Sauvegarder les données d'embeddings obtenues
        (incluant potentiellement les textes originaux et d'autres métadonnées)
        dans un fichier au format JSON.

La branche OpenAI a été retirée (#4258) : elle demandait le point d'accès
`embeddings` par un client SDK nu, que **aucun compteur ne voyait** (le point
de comptage ne sert que les complétions de chat) et qu'aucun appelant de
production n'atteignait. Un appelant qui demande un modèle OpenAI par son nom
reçoit une erreur qui nomme le remplaçant déclaré et compté,
`services/semantic_retrieval.embed_texts` — jamais un repli silencieux sur le
modèle local, qui répondrait à une question posée à un autre service.

L'import de Sentence Transformers est conditionnel : son absence lève une
`ImportError` au moment de l'appel, pas au moment de l'import.
"""

import json
from pathlib import Path
from typing import Dict, Any
from typing import List
import logging

try:
    from sentence_transformers import SentenceTransformer
except ImportError:
    SentenceTransformer = None

logger = logging.getLogger(__name__)


def get_embeddings_for_chunks(
    text_chunks: List[str], embedding_model_name: str
) -> List[List[float]]:
    """
    Génère les embeddings pour une liste de morceaux de texte en utilisant un modèle spécifié.

    Cette fonction prend une liste de chaînes de caractères (morceaux de texte) et le nom
    d'un modèle d'embedding, puis retourne une liste d'embeddings (chaque embedding
    étant une liste de flottants).

    Supporte les modèles Sentence Transformers (par exemple, "all-MiniLM-L6-v2").
    La famille OpenAI (par exemple, "text-embedding-3-small") a été retirée
    (#4258) : elle est **refusée**, et l'erreur nomme le service qui la sert
    aujourd'hui (`semantic_retrieval.embed_texts`).

    :param text_chunks: Une liste de chaînes de caractères, où chaque chaîne est un morceau
                        de texte pour lequel un embedding doit être généré.
    :type text_chunks: List[str]
    :param embedding_model_name: Le nom du modèle d'embedding à utiliser.
                                 Un modèle Sentence Transformer (par exemple, "all-MiniLM-L6-v2").
                                 Un nom de modèle OpenAI ("text-embedding-*") est refusé.
    :type embedding_model_name: str

    :return: Une liste d'embeddings, où chaque embedding est une liste de flottants.
             L'ordre des embeddings correspond à l'ordre des morceaux de texte en entrée.
    :rtype: List[List[float]]

    :raises ImportError: Si la bibliothèque 'sentence-transformers' n'est pas installée
                         lors de la tentative d'utilisation du modèle correspondant.
    :raises NotImplementedError: Si le `embedding_model_name` est celui d'un modèle OpenAI
                                 ("text-embedding-*") : la branche a été retirée (#4258) et
                                 l'erreur nomme `semantic_retrieval.embed_texts`, le
                                 remplaçant déclaré et compté.
    :raises ValueError: Si le modèle Sentence Transformer ne peut pas être chargé ou si une
                        erreur survient pendant la génération des embeddings avec Sentence Transformers.
    :raises RuntimeError: Pour des erreurs d'exécution inattendues avec Sentence Transformers.
    :raises Exception: Pour d'autres erreurs inattendues non explicitement gérées.
    """
    # La famille OpenAI n'est plus servie ici (#4258) : la branche partait par un
    # client SDK nu, hors du point de comptage, et aucun appelant de production
    # ne l'atteignait. On dit où aller, plutôt que de répondre silencieusement
    # par le modèle local à une question posée à un autre service.
    if embedding_model_name.startswith("text-embedding-"):
        raise NotImplementedError(
            f"Le modèle d'embedding '{embedding_model_name}' (famille OpenAI) n'est "
            "plus servi par argumentation_analysis.nlp.embedding_utils : cette "
            "branche a été retirée (#4258) parce qu'aucun appelant de production "
            "ne l'utilisait et que sa requête n'était vue par aucun compteur. "
            "Utilisez argumentation_analysis.services.semantic_retrieval.embed_texts, "
            "qui passe par la route d'embeddings déclarée et comptée."
        )
    else:
        # Supposition : les autres modèles sont des Sentence Transformers.
        # Ce bloc gère la génération d'embeddings en utilisant la bibliothèque sentence-transformers.
        if SentenceTransformer is None:
            # Commentaire : Vérification similaire à celle d'OpenAI pour sentence-transformers.
            raise ImportError(
                f"La bibliothèque 'sentence-transformers' est requise pour le modèle '{embedding_model_name}' "
                "mais n'a pas pu être importée. Veuillez l'installer."
            )
        try:
            logger.info(
                f"Chargement du modèle Sentence Transformer: {embedding_model_name}"
            )
            model = SentenceTransformer(embedding_model_name)  # Chargement du modèle
            logger.info(
                f"Génération des embeddings avec {embedding_model_name} pour {len(text_chunks)} morceaux."
            )
            embeddings_np = model.encode(
                text_chunks
            )  # Génération des embeddings (typiquement un ndarray NumPy)

            # Conversion en liste de listes de flottants Python standard
            # Commentaire : Assure un format de sortie cohérent, quel que soit le type de retour de model.encode().
            embeddings: List[List[float]]
            if hasattr(embeddings_np, "tolist"):
                embeddings = (
                    embeddings_np.tolist()
                )  # Méthode standard pour les arrays NumPy
            else:
                # Cas de repli si embeddings_np n'est pas un array NumPy (par exemple, déjà une liste de listes)
                embeddings = [list(map(float, emb)) for emb in embeddings_np]
            logger.info("Embeddings générés avec succès.")
            return embeddings
        except OSError as e:
            # Commentaire : OSError peut survenir si le modèle n'est pas trouvé localement
            # et que le téléchargement échoue (problème de réseau, nom de modèle incorrect).
            logger.error(
                f"Erreur lors du chargement du modèle Sentence Transformer '{embedding_model_name}': {e}"
            )
            raise ValueError(
                f"Impossible de charger le modèle Sentence Transformer '{embedding_model_name}'. Vérifiez le nom du modèle et votre connexion internet. Erreur: {e}"
            )
        except RuntimeError as e:
            logger.error(
                f"Erreur d'exécution lors de la génération des embeddings avec Sentence Transformer '{embedding_model_name}': {e}"
            )
            raise RuntimeError(
                f"Erreur d'exécution avec Sentence Transformer '{embedding_model_name}': {e}"
            )
        except Exception as e:
            logger.error(
                f"Erreur inattendue lors de la génération des embeddings avec Sentence Transformer '{embedding_model_name}': {e}"
            )
            # Encapsule l'exception originale dans un ValueError pour plus de contexte.
            raise ValueError(
                f"Erreur inattendue avec Sentence Transformer '{embedding_model_name}': {e}"
            )


def save_embeddings_data(embeddings_data: Dict[str, Any], output_path: Path) -> bool:
    """
    Sauvegarde les données d'embeddings dans un fichier JSON.

    Les données peuvent inclure les embeddings eux-mêmes, les morceaux de texte
    originaux, et d'autres métadonnées pertinentes.

    :param embeddings_data: Un dictionnaire contenant les données d'embeddings.
                            La structure attendue est flexible mais devrait contenir
                            au moins une clé pour les embeddings.
    :type embeddings_data: Dict[str, Any]
    :param output_path: Le chemin (objet Path) du fichier où sauvegarder les données.
                        Le répertoire parent sera créé s'il n'existe pas.
    :type output_path: Path

    :return: True si la sauvegarde a réussi, False sinon.
    :rtype: bool

    :raises IOError: Si une erreur d'entrée/sortie se produit pendant l'écriture du fichier.
                     (Note: la fonction actuelle capture IOError et retourne False,
                      mais pour la conformité PEP 257, on le mentionne ici).
    :raises Exception: Pour d'autres erreurs inattendues pendant la sauvegarde.
                       (Note: la fonction actuelle capture Exception et retourne False).
    """
    logger.info(f"Tentative de sauvegarde des données d'embeddings vers {output_path}")
    try:
        # S'assurer que le répertoire parent existe
        # Commentaire : S'assure que le répertoire de destination existe avant d'écrire le fichier.
        # L'option `parents=True` crée les répertoires parents nécessaires.
        # `exist_ok=True` évite une erreur si le répertoire existe déjà.
        output_path.parent.mkdir(parents=True, exist_ok=True)
        logger.debug(
            f"Répertoire parent {output_path.parent} pour la sauvegarde vérifié/créé."
        )

        with open(output_path, "w", encoding="utf-8") as f:
            # Commentaire : Utilisation de json.dump pour sérialiser le dictionnaire en JSON.
            # `ensure_ascii=False` permet de sauvegarder correctement les caractères non-ASCII.
            # `indent=4` formate le JSON pour une meilleure lisibilité.
            json.dump(embeddings_data, f, ensure_ascii=False, indent=4)

        logger.info(
            f"[OK] Données d'embeddings sauvegardées avec succès dans {output_path}"
        )
        return True
    except IOError as e:  # Gestion spécifique des erreurs d'entrée/sortie
        logger.error(
            f"❌ Erreur d'E/S lors de la sauvegarde des embeddings dans {output_path}: {e}",
            exc_info=True,
        )
        return False
    except Exception as e:  # Gestion des autres erreurs potentielles
        logger.error(
            f"❌ Erreur inattendue lors de la sauvegarde des embeddings dans {output_path}: {e}",
            exc_info=True,
        )
        return False


if __name__ == "__main__":
    # Exemple d'utilisation (modèle local ; la famille OpenAI est refusée,
    # #4258 — le remplaçant déclaré et compté est
    # `services.semantic_retrieval.embed_texts`).
    # Pour tester, décommentez et assurez-vous que le modèle local est
    # disponible (il se télécharge au premier usage).
    # logging.basicConfig(level=logging.INFO)
    # try:
    #     sample_chunks = [
    #         "Ceci est le premier morceau de texte.",
    #         "Voici un autre exemple de texte pour l'embedding.",
    #         "Les modèles d'intelligence artificielle transforment le monde."
    #     ]
    #     model_name = "all-MiniLM-L6-v2"
    #
    #     print(f"Génération des embeddings pour {len(sample_chunks)} morceaux avec le modèle {model_name}...")
    #     embeddings_result = get_embeddings_for_chunks(sample_chunks, model_name)
    #
    #     print(f"Embeddings générés avec succès ({len(embeddings_result)} embeddings).")
    #     for i, emb in enumerate(embeddings_result):
    #         print(f"  Embedding {i+1} (longueur: {len(emb)}): {emb[:5]}... (premiers 5 éléments)")
    #
    # except NotImplementedError as e:
    #     logger.error(f"Erreur d'implémentation: {e}")
    # except Exception as e:
    #     logger.error(f"Une erreur inattendue est survenue: {e}")
    pass
