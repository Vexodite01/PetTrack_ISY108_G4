"""
Start PetTrack on this computer:   python run.py

Uses the Waitress server (works on Windows) when it is installed, otherwise Flask's built-in
server (never in debug mode). Listens on 127.0.0.1 only, so other devices cannot connect unless
you change HOST in .env. For online hosting see docs/DEPLOYMENT.md (HOST/PORT come from the
environment there too).
"""
import os

from app import create_app

app = create_app()

if __name__ == "__main__":
    host = os.environ.get("HOST", "127.0.0.1")
    port = int(os.environ.get("PORT", "5000"))
    try:
        from waitress import serve
    except ImportError:
        print(f"PetTrack running on http://{host}:{port}  (Flask server; press Ctrl+C to stop)")
        app.run(host=host, port=port, debug=False)
    else:
        print(f"PetTrack running on http://{host}:{port}  (press Ctrl+C to stop)")
        serve(app, host=host, port=port, threads=8)
