# argumentation_analysis/config/settings.py
from pydantic import SecretStr, HttpUrl, Field, DirectoryPath, computed_field
from pydantic_settings import BaseSettings, SettingsConfigDict
from typing import Optional, List
from pathlib import Path

from argumentation_analysis.config.env_loader import EnvironmentManager

# Import-time auto-load: fill the names the process lacks, never replace a
# value a caller imposed after startup (#3116 — a late first import of this
# module used to rewrite os.environ over such a value).
EnvironmentManager(fill_only=True)

# Le défaut de modèle de chat, en UN seul endroit (#2377, DoD item 4).
# « gpt-5.6-luna » était recopié sur 4 surfaces hors résolveur : les deux
# classes de settings ci-dessous, `service_manager.default_model_id`, et le
# repli de `create_llm_service`. Deux défauts qui divergent est exactement
# comment une flotte se coupe en deux modèles — ici ils ne peuvent plus.
# #2728 a retiré `service_manager.default_model_id` (dernier lecteur parti
# avec la soustraction du site service_setup) : il reste le défaut de
# `OpenAISettings.chat_model_id` et le repli de la fabrique, qui pointent
# ici tous les deux.
# Vit dans ce module (et non dans `core/llm_service.py`) parce que celui-ci
# importe `settings` : la dépendance va dans un seul sens.
# Valeur : « gpt-6-luna » (étape 2 du renouvellement des ids, étape 1 = #3926).
# Mesuré le 2026-12-07 18:14Z : la route OpenAI du projet liste cet id.
# Famille reasoning — la politique d'échantillonnage de
# `core/llm_service.py` (`REASONING_MODEL_PREFIXES`) le reconnaît par préfixe,
# les autres tables de famille (`model_family.py`) par « gpt- ». Les copies qui
# suivent la constante portent la même valeur, un test d'accord les tient :
# `.env.example`, `config/.env.template`, `Dockerfile`, `docker-compose.yml`.
# Un siège dont le `.env` fixe `OPENAI_CHAT_MODEL_ID` garde SA valeur : la
# constante n'est que le repli du résolveur.
DEFAULT_CHAT_MODEL_ID = "gpt-6-luna"


class OpenAISettings(BaseSettings):
    # #2713: absent is None. The former default, "sk-dummy-key-for-testing"
    # (f67a6f72c), made every `if settings.openai.api_key:` true on a seat
    # with no key. The alias is gone too: env_prefix "OPENAI_" already
    # derives OPENAI_API_KEY from the field name.
    api_key: Optional[SecretStr] = None
    chat_model_id: str = DEFAULT_CHAT_MODEL_ID
    base_url: Optional[HttpUrl] = None
    model_config = SettingsConfigDict(env_prefix="OPENAI_", extra="ignore")


class AzureOpenAISettings(BaseSettings):
    api_key: Optional[SecretStr] = Field(None, alias="AZURE_OPENAI_API_KEY")
    endpoint: Optional[HttpUrl] = Field(None, alias="AZURE_OPENAI_ENDPOINT")
    deployment_name: Optional[str] = Field(
        None, alias="AZURE_OPENAI_CHAT_DEPLOYMENT_NAME"
    )
    # Pas de défaut ici, à la différence des autres surfaces (#2377) : côté
    # Azure ce champ porte un **nom de déploiement**, propre au tenant — le
    # défautter à un id de modèle OpenAI était une valeur sans signification
    # sur ce provider, que seul un lecteur de ce champ aurait pu prendre pour
    # la route d'Azure. Aucun code ne le lit aujourd'hui (la branche Azure de
    # `create_llm_service` construit sur `deployment_name`, #2711 B) : `None`
    # dit l'absence au lieu de nommer un modèle que rien ne sert.
    chat_model_id: Optional[str] = None
    model_config = SettingsConfigDict(
        env_prefix="AZURE_OPENAI_",
        extra="ignore",
    )


class TikaSettings(BaseSettings):
    server_endpoint: HttpUrl = "https://tika.open-webui.myia.io/tika"
    server_timeout: int = 600
    model_config = SettingsConfigDict(env_prefix="TIKA_")


class JinaSettings(BaseSettings):
    reader_prefix: HttpUrl = "https://r.jina.ai/"
    model_config = SettingsConfigDict(env_prefix="JINA_")


class NetworkSettings(BaseSettings):
    breaker_fail_max: int = 5
    breaker_reset_timeout: int = 60
    retry_stop_after_attempt: int = 3
    retry_wait_multiplier: int = 1
    retry_wait_min: int = 2
    retry_wait_max: int = 10
    default_timeout: float = (
        90.0  # Increased from 15.0s to 90.0s for gpt-5.6-luna compatibility (D3.1.1)
    )
    model_config = SettingsConfigDict(env_prefix="NETWORK_")


class UISettings(BaseSettings):
    temp_download_dir: Path = Path("temp_downloads")
    plaintext_extensions: List[str] = [
        ".txt",
        ".md",
        ".json",
        ".xml",
        ".html",
        ".css",
        ".js",
    ]
    model_config = SettingsConfigDict(env_prefix="UI_")


class ServiceManagerSettings(BaseSettings):
    enable_hierarchical: bool = True
    enable_specialized_orchestrators: bool = True
    enable_communication_middleware: bool = True
    max_concurrent_analyses: int = 10
    analysis_timeout: int = 300  # 5 minutes
    auto_cleanup: bool = True
    save_results: bool = True
    results_dir: Path = Path("_temp/service_manager_results")
    data_dir: Path = Path("data")
    default_llm_service_id: str = "openai"
    hierarchical_channel_id: str = "hierarchical_main"
    model_config = SettingsConfigDict(env_prefix="SERVICE_MANAGER_")


class JVMSettings(BaseSettings):
    # 15, not 11, and not 17. Measured 2026-08-24 across the 1.28 fat jar, the
    # 1.29 fat jar and a 1.31 Maven assembly: the highest class-file major
    # outside META-INF/versions/ is 59 = Java 15 in all three, carried by a real
    # class (org/tweetyproject/action/grounding/VarsNeqRequirement), and 120 of
    # the 129 Tweety classes this repo names by FQCN sit above major 55. A JDK 11
    # therefore passes this floor and then fails EVERY class load -- silently, as
    # skips rather than errors. 17 would also be true today but would over-claim:
    # the library asks for 15, and pinning the floor to what we happen to ship
    # would make the next JDK bump look like a requirement change.
    #
    # jvm_setup ignores JAVA_HOME and uses the JDK in portable_jdk/ (17.0.12 below,
    # also what CI runs). A JDK under this floor found there is rejected and a
    # portable one is downloaded instead.
    min_java_version: int = 15
    min_heap_size: str = "256m"
    max_heap_size: str = "2048m"

    # Configuration JDK portable
    jdk_version: str = "17.0.12"
    jdk_build: str = "7"
    jdk_url_template: str = (
        "https://github.com/adoptium/temurin{maj_v}-binaries/releases/download/jdk-{v}%2B{b}/OpenJDK{maj_v}U-jdk_{arch}_{os}_hotspot_{v}_{b_flat}.zip"
    )
    # Configuration des librairies Java (Tweety)
    tweety_version: str = "1.31"
    tweety_libs_dir: Path = Path("libs/tweety")
    # #1874 / #1959: modules held at a version other than tweety_version, as
    # "groupId:artifactId:version" separated by commas. Empty by default because
    # a pin is only needed when the target version REMOVES a CLASS a consumer
    # names. The 1.31 bump (handled here, see #1959 R896 rework) resolved every
    # name the production code resolves through ``jpype.JClass`` in
    # ``bipolar_handler.__init__``:
    #   - BArgument   -> dung.syntax.Argument
    #   - BinaryAttack / Attack -> dung.syntax.Attack
    #   - BinarySupport -> bipolar.syntax.Support(Argument, Argument)
    #   - EvidentialArgumentationFramework /
    #     NecessityArgumentationFramework -> BipolarArgumentationFramework
    #     parameterised by Support.Type.EVIDENTIAL / NECESSITY.
    # Hence the previous ``bipolar:1.30`` pin is no longer needed at 1.31 -- the
    # capability is preserved by migration, not by pinning back. A pin would
    # only be required if a future bump REMOVES something we expose.
    tweety_pinned_modules: str = ""
    # Modules kept OUT of the assembly, as "groupId:artifactId" separated by
    # commas. Default exclusions under #1874 / #1959:
    #   - ``org.tweetyproject:web``         (Servlet/JSP UI; never imported here)
    #   - ``gurobi:gurobi``                  (commercial solver licence; 404 on Central)
    #   - ``isula:isula``                    (iSAT research licence; 404 on Central)
    #   - ``jspf:core``                      (Java Solver Pathfinding; 404 on Central)
    # Excluding these shrinks the closure from 155 to 74 jars, all 74 served
    # by Maven Central, so ``tweetyproject.org/mvn/`` is no longer a required
    # host (it was the SPOF #1874 treated).
    tweety_excluded_modules: str = (
        "org.tweetyproject:web,gurobi:gurobi,isula:isula,jspf:core"
    )
    native_libs_dir: Path = Path("libs/native")

    # External tools
    ext_tools_dir: Path = Path("ext_tools")
    clingo_version: str = "5.4.0"

    # EnvironmentManager loads the root .env before defaults are constructed,
    # so JVM_TWEETY_PINNED_MODULES reaches this settings object via os.environ.
    model_config = SettingsConfigDict(env_prefix="JVM_", extra="ignore")


class AppSettings(BaseSettings):
    model_config = SettingsConfigDict(extra="ignore")

    # Child settings
    openai: OpenAISettings = OpenAISettings()
    tika: TikaSettings = TikaSettings()
    jina: JinaSettings = JinaSettings()
    network: NetworkSettings = NetworkSettings()
    ui: UISettings = UISettings()
    service_manager: ServiceManagerSettings = ServiceManagerSettings()
    jvm: JVMSettings = JVMSettings()
    # No Azure block here (#2711 B). Its only reader was ``KernelBuilder``,
    # retired with no caller; ``create_llm_service`` now instantiates
    # ``AzureOpenAISettings`` when it builds an Azure service, the same way it
    # reads the OpenAI environment at call time. A copy frozen on this singleton
    # at import time would be a second surface for the same configuration.

    # App-level settings
    debug_mode: bool = Field(False, alias="DEBUG")
    environment: str = "development"
    passphrase: Optional[SecretStr] = Field(None, alias="TEXT_CONFIG_PASSPHRASE")
    encryption_key: Optional[SecretStr] = Field(None, alias="ENCRYPTION_KEY")
    enable_jvm: bool = Field(True, alias="ENABLE_JVM")
    use_mock_llm: bool = Field(False, alias="USE_MOCK_LLM")
    MOCK_LLM: bool = Field(False, alias="MOCK_LLM")
    libs_dir: Optional[DirectoryPath] = Field(None, alias="LIBS_DIR")

    # Derived Paths
    project_root: Path = Path(__file__).resolve().parents[2]

    @computed_field
    @property
    def config_dir(self) -> Path:
        return self.project_root / "argumentation_analysis" / "data"

    @computed_field
    @property
    def config_file_json(self) -> Path:
        return self.config_dir / "extract_sources.json"

    @computed_field
    @property
    def config_file_enc(self) -> Path:
        return self.config_dir / "extract_sources.json.gz.enc"

    @computed_field
    @property
    def config_file(self) -> Path:
        # For legacy compatibility, CONFIG_FILE pointed to the encrypted file
        return self.config_file_enc


settings = AppSettings()
