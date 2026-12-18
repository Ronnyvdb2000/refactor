"""Xgboost v3 artifacts.

Runtime settings and collaborators are explicit keyword dependencies.
The original entry module supplies these to retain its public API.
"""

import os
from typing import List
import joblib

def valideer_modelbestand(
    bestandsnaam: str,
    features: List[str],
    horizon: str,
    stil: bool=False,
    *,
    MIN_MODEL_BYTES,
) -> bool:
    if not os.path.isfile(bestandsnaam):

        if not stil:
            print(
                f"[{horizon}] ❌ "
                f"bestand ontbreekt: "
                f"{bestandsnaam}"
            )

        return False

    try:

        grootte = os.path.getsize(
            bestandsnaam
        )

    except Exception as e:

        if not stil:
            print(
                f"[{horizon}] ❌ "
                f"bestandsgrootte niet "
                f"leesbaar: {e}"
            )

        return False

    if grootte < MIN_MODEL_BYTES:

        if not stil:
            print(
                f"[{horizon}] ❌ "
                f"bestand te klein: "
                f"{grootte} bytes"
            )

        return False

    try:

        model = joblib.load(
            bestandsnaam
        )

    except Exception as e:

        if not stil:
            print(
                f"[{horizon}] ❌ "
                f"joblib.load mislukt: "
                f"{e}"
            )

        return False

    if not hasattr(
        model,
        "predict_proba",
    ):

        if not stil:
            print(
                f"[{horizon}] ❌ "
                f"model heeft geen "
                f"predict_proba()"
            )

        return False

    opgeslagen_features = getattr(
        model,
        "feature_names_in_",
        None,
    )

    if opgeslagen_features is None:

        if not stil:
            print(
                f"[{horizon}] ❌ "
                f"feature_names_in_ ontbreekt"
            )

        return False

    opgeslagen_features = list(
        opgeslagen_features
    )

    if opgeslagen_features != list(
        features
    ):

        if not stil:

            print(
                f"[{horizon}] ❌ "
                f"features komen niet overeen."
            )

            print(
                f"    Verwacht: "
                f"{features}"
            )

            print(
                f"    Model:    "
                f"{opgeslagen_features}"
            )

        return False

    if not stil:

        print(
            f"[{horizon}] ✅ geldig model "
            f"({grootte:,} bytes, "
            f"{len(opgeslagen_features)} features)"
        )

    return True


def sla_model_veilig_op(
    model,
    horizon: str,
    features: List[str],
    *,
    MIN_MODEL_BYTES,
    MODEL_DIR,
    MODEL_VERSIE,
    valideer_modelbestand,
) -> str:
    bestandsnaam = (
        os.path.join(MODEL_DIR, f"{MODEL_VERSIE}_{horizon}_model.pkl")
    )

    os.makedirs(MODEL_DIR, exist_ok=True)

    tijdelijk_bestand = (
        f"{bestandsnaam}.tmp"
    )

    print(
        f"[{horizon}] Model veilig opslaan "
        f"naar {bestandsnaam}..."
    )

    # --------------------------------------------------------
    # Eventueel oud tijdelijk bestand verwijderen
    # --------------------------------------------------------

    if os.path.exists(
        tijdelijk_bestand
    ):

        try:
            os.remove(
                tijdelijk_bestand
            )
        except OSError:
            pass  # Best-effort temporary-file cleanup.

    # --------------------------------------------------------
    # Eerst naar .tmp schrijven
    # --------------------------------------------------------

    try:

        joblib.dump(
            model,
            tijdelijk_bestand,
        )

    except Exception as e:

        if os.path.exists(
            tijdelijk_bestand
        ):

            try:
                os.remove(
                    tijdelijk_bestand
                )
            except OSError:
                pass  # Best-effort temporary-file cleanup.

        raise RuntimeError(
            f"[{horizon}] joblib.dump "
            f"mislukt: {e}"
        ) from e

    # --------------------------------------------------------
    # Tijdelijk bestand controleren
    # --------------------------------------------------------

    if not os.path.isfile(
        tijdelijk_bestand
    ):

        raise RuntimeError(
            f"[{horizon}] tijdelijk "
            f"modelbestand bestaat niet."
        )

    grootte = os.path.getsize(
        tijdelijk_bestand
    )

    print(
        f"[{horizon}] Tijdelijk model: "
        f"{grootte:,} bytes"
    )

    if grootte < MIN_MODEL_BYTES:

        try:
            os.remove(
                tijdelijk_bestand
            )
        except OSError:
            pass  # Best-effort temporary-file cleanup.

        raise RuntimeError(
            f"[{horizon}] tijdelijk "
            f"modelbestand is ongeldig "
            f"({grootte} bytes)."
        )

    # --------------------------------------------------------
    # Tijdelijk bestand laden
    # --------------------------------------------------------

    try:

        controle_model = joblib.load(
            tijdelijk_bestand
        )

    except Exception as e:

        try:
            os.remove(
                tijdelijk_bestand
            )
        except OSError:
            pass  # Best-effort temporary-file cleanup.

        raise RuntimeError(
            f"[{horizon}] tijdelijk "
            f"model kan niet geladen "
            f"worden: {e}"
        ) from e

    # --------------------------------------------------------
    # predict_proba
    # --------------------------------------------------------

    if not hasattr(
        controle_model,
        "predict_proba",
    ):

        try:
            os.remove(
                tijdelijk_bestand
            )
        except OSError:
            pass  # Best-effort temporary-file cleanup.

        raise RuntimeError(
            f"[{horizon}] model heeft "
            f"geen predict_proba()."
        )

    # --------------------------------------------------------
    # Featurecontrole
    # --------------------------------------------------------

    opgeslagen_features = getattr(
        controle_model,
        "feature_names_in_",
        None,
    )

    if opgeslagen_features is None:

        try:
            os.remove(
                tijdelijk_bestand
            )
        except OSError:
            pass  # Best-effort temporary-file cleanup.

        raise RuntimeError(
            f"[{horizon}] model bevat "
            f"geen feature_names_in_."
        )

    opgeslagen_features = list(
        opgeslagen_features
    )

    if opgeslagen_features != list(
        features
    ):

        try:
            os.remove(
                tijdelijk_bestand
            )
        except OSError:
            pass  # Best-effort temporary-file cleanup.

        raise RuntimeError(
            f"[{horizon}] features "
            f"komen niet overeen.\n"
            f"Verwacht: {features}\n"
            f"Model:    {opgeslagen_features}"
        )

    # --------------------------------------------------------
    # Atomair vervangen
    #
    # BELANGRIJK:
    # Een bestaand geldig model wordt pas hier vervangen,
    # nadat het nieuwe model volledig gecontroleerd is.
    # --------------------------------------------------------

    try:

        os.replace(
            tijdelijk_bestand,
            bestandsnaam,
        )

    except Exception as e:

        if os.path.exists(
            tijdelijk_bestand
        ):

            try:
                os.remove(
                    tijdelijk_bestand
                )
            except OSError:
                pass  # Best-effort temporary-file cleanup.

        raise RuntimeError(
            f"[{horizon}] atomair "
            f"vervangen van model "
            f"mislukt: {e}"
        ) from e

    # --------------------------------------------------------
    # Eindcontrole na replace
    # --------------------------------------------------------

    if not valideer_modelbestand(
        bestandsnaam,
        features,
        horizon,
        stil=False,
    ):

        raise RuntimeError(
            f"[{horizon}] modelbestand "
            f"faalt eindcontrole na opslaan."
        )

    print(
        f"[{horizon}] ✅ Model succesvol "
        f"opgeslagen en gevalideerd."
    )

    return bestandsnaam


def controleer_alle_modelbestanden(
    *,
    FEATURE_COLUMNS,
    HORIZONS,
    MODEL_DIR,
    MODEL_VERSIE,
    valideer_modelbestand,
) -> bool:
    print("")
    print("=" * 70)
    print("CONTROLE VAN XGBOOSTV3 MODELFILES")
    print("=" * 70)

    aantal_geldig = 0

    for horizon in HORIZONS:

        bestandsnaam = (
            os.path.join(MODEL_DIR, f"{MODEL_VERSIE}_{horizon}_model.pkl")
        )

        print(
            f"[{horizon}] Controle: "
            f"{bestandsnaam}"
        )

        geldig = valideer_modelbestand(
            bestandsnaam,
            FEATURE_COLUMNS,
            horizon,
            stil=False,
        )

        if geldig:

            aantal_geldig += 1

        else:

            print(
                f"[{horizon}] ⚠️ "
                f"Geen geldig model beschikbaar."
            )

    print("=" * 70)

    if aantal_geldig == 0:

        print(
            "❌ GEEN ENKEL GELDIG "
            "XGBOOSTV3 MODEL BESCHIKBAAR."
        )

        raise RuntimeError(
            "Er is geen enkel geldig "
            "XGBoostV3 model beschikbaar."
        )

    print(
        f"✅ {aantal_geldig}/"
        f"{len(HORIZONS)} "
        f"XGBoostV3 modellen geldig."
    )

    print(
        "Niet-beschikbare horizons worden "
        "overgeslagen totdat voldoende "
        "historische data beschikbaar is."
    )

    print("=" * 70)

    return True


def verwijder_ongeldige_placeholders(
    *,
    FEATURE_COLUMNS,
    HORIZONS,
    MIN_MODEL_BYTES,
    MODEL_DIR,
    MODEL_VERSIE,
    valideer_modelbestand,
) -> None:
    print("")
    print(
        "Controle op oude lege/corrupte "
        "modelbestanden..."
    )

    for horizon in HORIZONS:

        bestandsnaam = (
            os.path.join(MODEL_DIR, f"{MODEL_VERSIE}_{horizon}_model.pkl")
        )

        if not os.path.isfile(
            bestandsnaam
        ):
            continue

        geldig = valideer_modelbestand(
            bestandsnaam,
            FEATURE_COLUMNS,
            horizon,
            stil=True,
        )

        if geldig:
            continue

        grootte = os.path.getsize(
            bestandsnaam
        )

        # Alleen duidelijk ongeldige kleine bestanden
        # automatisch verwijderen.
        if grootte < MIN_MODEL_BYTES:

            try:

                os.remove(
                    bestandsnaam
                )

                print(
                    f"[{horizon}] 🧹 "
                    f"Oude ongeldige placeholder "
                    f"verwijderd: "
                    f"{bestandsnaam} "
                    f"({grootte} bytes)"
                )

            except Exception as e:

                raise RuntimeError(
                    f"[{horizon}] Kan ongeldig "
                    f"placeholderbestand niet "
                    f"verwijderen: {e}"
                ) from e

        else:

            # Een groter maar corrupt bestand mag niet
            # automatisch verwijderd worden.
            print(
                f"[{horizon}] ⚠️ Ongeldig "
                f"modelbestand van {grootte:,} bytes "
                f"blijft staan voor handmatige controle."
            )
