import os
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from google import genai
from google.genai import types
from supabase import create_client, Client

app = FastAPI()

GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY")
SUPABASE_URL = os.environ.get("SUPABASE_URL")
SUPABASE_KEY = os.environ.get("SUPABASE_KEY")  # na serwerze najlepiej service_role key

supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
gemini_client = genai.Client(api_key=GEMINI_API_KEY)


class ZadanieAnalizy(BaseModel):
    licencja: str
    prompt: str


class ZadanieAnalizyRynku(BaseModel):
    licencja: str
    prompt: str
    system_instruction: str = "Jesteś analitykiem finansowym."


class ZadanieSprawdzenia(BaseModel):
    licencja: str


def _sprawdz_klucz_lub_blad(klucz: str) -> dict:
    res = supabase.rpc("sprawdz_licencje", {"p_klucz": klucz}).execute()
    dane = res.data or {}
    if not dane.get("ok"):
        powod = dane.get("powod")
        if powod == "wyczerpany_limit":
            raise HTTPException(
                status_code=403,
                detail="Limit analiz w pakiecie został wyczerpany. Dokup pakiet lub wpisz własny klucz API.",
            )
        raise HTTPException(
            status_code=401,
            detail="Nieprawidłowy lub nieaktywny klucz licencyjny.",
        )
    return dane


def _zuzyj_analize_lub_blad(klucz: str) -> dict:
    res = supabase.rpc("zuzyj_analize", {"p_klucz": klucz}).execute()
    dane = res.data or {}
    if not dane.get("ok"):
        powod = dane.get("powod")
        if powod == "wyczerpany_limit":
            raise HTTPException(
                status_code=403,
                detail="Limit analiz w pakiecie został wyczerpany. Dokup pakiet lub wpisz własny klucz API.",
            )
        raise HTTPException(
            status_code=401,
            detail="Nieprawidłowy lub nieaktywny klucz licencyjny.",
        )
    return dane


@app.get("/")
def health_check():
    return {"status": "Serwer licencyjny AnalizatorSF działa poprawnie."}


@app.post("/api/sprawdz-licencje")
def sprawdz_licencje(dane: ZadanieSprawdzenia):
    klucz = dane.licencja.strip()
    info = _sprawdz_klucz_lub_blad(klucz)
    return {
        "aktywna": True,
        "limit_analiz": info.get("limit_analiz", 0),
        "uzyte_analizy": info.get("uzyte_analizy", 0),
        "pozostalo": max(0, int(info.get("pozostalo", 0))),
    }


@app.post("/api/analiza")
def wykonaj_analize(dane: ZadanieAnalizy):
    klucz = dane.licencja.strip()
    # Najpierw sprawdzamy bez pobierania 1 analizy, żeby nie pobierać limitu przy błędzie Gemini
    _sprawdz_klucz_lub_blad(klucz)

    try:
        response = gemini_client.models.generate_content(
            model="gemini-3.8-flash",
            contents=dane.prompt,
        )
        tekst_raportu = response.text
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Błąd komunikacji z Gemini API: {str(e)}")

    uzycie = _zuzyj_analize_lub_blad(klucz)

    return {
        "tekst_raportu": tekst_raportu,
        "pozostalo_analiz": uzycie.get("pozostalo", 0),
    }


@app.post("/api/analiza-rynku")
def wykonaj_analize_rynku(dane: ZadanieAnalizyRynku):
    try:
        klucz = dane.licencja.strip()
        _sprawdz_klucz_lub_blad(klucz)

        response = gemini_client.models.generate_content(
            model="gemini-3.8-flash",
            contents=dane.prompt,
            config=types.GenerateContentConfig(
                system_instruction=dane.system_instruction,
                temperature=0.0,
                tools=[{"google_search": {}}],
            ),
        )
        tekst_raportu = response.text

        uzycie = _zuzyj_analize_lub_blad(klucz)

        return {
            "tekst_raportu": tekst_raportu,
            "pozostalo_analiz": uzycie.get("pozostalo", 0),
        }

    except HTTPException:
        raise
    except Exception as e:
        import traceback
        error_details = traceback.format_exc()
        print("--- SZCZEGÓŁY BŁĘDU PYTHON ---")
        print(error_details)
        print("------------------------------")
        raise HTTPException(status_code=500, detail=f"Błąd serwera: {str(e)}")
