#!/usr/bin/env python
# -*- coding: utf-8 -*-

"""
Tests unitaires pour le module embedding_utils.py.
"""

import pytest
import json
from pathlib import Path

from unittest.mock import patch, MagicMock, mock_open

# Chemins pour le patching
SENTENCE_TRANSFORMER_PATH = (
    "argumentation_analysis.nlp.embedding_utils.SentenceTransformer"
)
MKDIR_PATH = "pathlib.Path.mkdir"  # Patching de la méthode mkdir de l'instance Path
OPEN_BUILTIN_PATH = "builtins.open"  # Pour mocker l'ouverture de fichier

# Importation des fonctions à tester
from argumentation_analysis.nlp.embedding_utils import (
    get_embeddings_for_chunks,
    save_embeddings_data,
)


# Fixtures pour les données de test
@pytest.fixture
def sample_text_chunks():
    return ["Ceci est un texte.", "Un autre texte ici."]


@pytest.fixture
def mock_sentence_transformer_model():
    """Simule un modèle SentenceTransformer."""
    model_mock = MagicMock(spec=SENTENCE_TRANSFORMER_PATH)
    # Simuler la méthode encode pour retourner une liste de listes (ou un ndarray convertible)
    model_mock.encode.return_value = [[0.7, 0.8, 0.9], [1.0, 1.1, 1.2]]
    return model_mock


# Tests pour get_embeddings_for_chunks


def test_openai_model_name_is_refused_with_its_replacement(sample_text_chunks):
    """#4258 — la branche OpenAI est retirée : l'appelant est renvoyé ailleurs.

    Refusé, et non servi en silence par le modèle local : une demande adressée
    à un autre service ne doit pas recevoir la réponse de celui-ci.
    """
    with pytest.raises(NotImplementedError) as excinfo:
        get_embeddings_for_chunks(sample_text_chunks, "text-embedding-3-small")

    assert "semantic_retrieval.embed_texts" in str(excinfo.value)


def test_get_embeddings_sentence_transformer_model(
    sample_text_chunks, mock_sentence_transformer_model
):
    """Teste la génération d'embeddings avec un modèle Sentence Transformer."""
    model_name = "all-MiniLM-L6-v2"

    with patch(
        SENTENCE_TRANSFORMER_PATH, return_value=mock_sentence_transformer_model
    ) as mock_st_constructor:
        embeddings = get_embeddings_for_chunks(sample_text_chunks, model_name)

        mock_st_constructor.assert_called_once_with(model_name)
        mock_sentence_transformer_model.encode.assert_called_once_with(
            sample_text_chunks
        )
        assert embeddings == [[0.7, 0.8, 0.9], [1.0, 1.1, 1.2]]


def test_get_embeddings_sentence_transformer_import_error(sample_text_chunks):
    """Teste ImportError si SentenceTransformer n'est pas installé."""
    with patch(SENTENCE_TRANSFORMER_PATH, None):  # Simule l'échec de l'import
        with pytest.raises(
            ImportError, match="La bibliothèque 'sentence-transformers' est requise"
        ):
            get_embeddings_for_chunks(sample_text_chunks, "some-st-model")


# Tests pour save_embeddings_data


@pytest.fixture
def sample_embeddings_data():
    return {"model": "test-model", "texts": ["a", "b"], "embeddings": [[0.1], [0.2]]}


def test_save_embeddings_data_success(tmp_path, sample_embeddings_data):
    """Teste la sauvegarde réussie des données d'embeddings."""
    output_file = tmp_path / "embeddings_output" / "test_embeddings.json"

    # Mocker Path.mkdir et open
    with patch(MKDIR_PATH) as mock_mkdir, patch(
        OPEN_BUILTIN_PATH, mock_open()
    ) as mock_file_open:
        success = save_embeddings_data(sample_embeddings_data, output_file)

        assert success is True
        mock_mkdir.assert_called_once_with(parents=True, exist_ok=True)
        mock_file_open.assert_called_once_with(output_file, "w", encoding="utf-8")

        # Vérifier que json.dump a été appelé avec les bonnes données
        # mock_file_open().write est ce que json.dump appelle indirectement.
        # Pour vérifier le contenu exact, il faudrait inspecter les appels à handle.write()
        # ou utiliser un mock plus sophistiqué pour json.dump.
        # Ici, on vérifie au moins que le fichier a été ouvert en écriture.
        # Pour une vérification plus poussée de json.dump:
        with patch(
            "argumentation_analysis.nlp.embedding_utils.json.dump"
        ) as mock_json_dump:
            save_embeddings_data(
                sample_embeddings_data, output_file
            )  # Appeler à nouveau avec le mock json.dump
            mock_json_dump.assert_called_once_with(
                sample_embeddings_data,
                mock_file_open(),  # Le handle de fichier mocké
                ensure_ascii=False,
                indent=4,
            )


def test_save_embeddings_data_io_error(tmp_path, sample_embeddings_data, caplog):
    """Teste la gestion d'une IOError lors de la sauvegarde."""
    output_file = tmp_path / "embeddings_io_error.json"

    with patch(MKDIR_PATH), patch(OPEN_BUILTIN_PATH, mock_open()), patch(
        "argumentation_analysis.nlp.embedding_utils.json.dump",
        side_effect=IOError("Test IOError"),
    ):
        success = save_embeddings_data(sample_embeddings_data, output_file)

        assert success is False
        assert "❌ Erreur d'E/S lors de la sauvegarde" in caplog.text
        assert "Test IOError" in caplog.text


def test_save_embeddings_data_other_exception(tmp_path, sample_embeddings_data, caplog):
    """Teste la gestion d'une exception générique lors de la sauvegarde."""
    output_file = tmp_path / "embeddings_other_error.json"

    with patch(MKDIR_PATH), patch(OPEN_BUILTIN_PATH, mock_open()), patch(
        "argumentation_analysis.nlp.embedding_utils.json.dump",
        side_effect=Exception("Test Generic Exception"),
    ):
        success = save_embeddings_data(sample_embeddings_data, output_file)

        assert success is False
        assert "❌ Erreur inattendue lors de la sauvegarde" in caplog.text
        assert "Test Generic Exception" in caplog.text


def test_save_embeddings_data_mkdir_fails(tmp_path, sample_embeddings_data, caplog):
    """Teste le cas où la création du répertoire parent échoue."""
    output_file = tmp_path / "dir_fail" / "embeddings.json"

    with patch(
        MKDIR_PATH, side_effect=OSError("Cannot create directory")
    ) as mock_mkdir, patch(
        OPEN_BUILTIN_PATH, mock_open()
    ):  # open ne sera pas appelé si mkdir échoue avant
        success = save_embeddings_data(sample_embeddings_data, output_file)

        assert success is False
        mock_mkdir.assert_called_once()
        # L'erreur est capturée par le `except Exception` générique dans save_embeddings_data
        assert "❌ Erreur d'E/S lors de la sauvegarde" in caplog.text
        assert "Cannot create directory" in caplog.text
