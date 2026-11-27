from app.tray.fhir_store import ensure_patient

TEST_PATIENTS = [
    ("TRAY-001", "Testovací", "Anna"),
    ("TRAY-002", "Testovací", "Bohumil"),
    ("TRAY-003", "Testovací", "Cecílie"),
    ("TRAY-004", "Testovací", "Dušan"),
    ("TRAY-005", "Testovací", "Eva"),
]


def main() -> None:
    for code, family, given in TEST_PATIENTS:
        p = ensure_patient(code, family, given)
        print(f"{code} -> Patient/{p['id']}")


if __name__ == "__main__":
    main()
