from fastapi import FastAPI, File, Form, UploadFile

from app.tray.identify import identify_tray

app = FastAPI(title="Tray identification")


@app.post("/tray/identify")
def identify(image: UploadFile = File(...), tray_code: str | None = Form(None), persist: bool = Form(True)) -> dict:
    return identify_tray(image.file.read(), tray_code=tray_code, persist=persist).dict()
