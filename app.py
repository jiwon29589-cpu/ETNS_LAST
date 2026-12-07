"""실행: python app.py  →  http://127.0.0.1:5000"""
import os

from relo import create_app

app = create_app()

if __name__ == "__main__":
    if not os.path.exists(app.config["DATABASE"]):
        print("DB가 없습니다. 먼저 'python scripts/seed_mock.py --reset'을 실행하세요.")
    app.run(host="127.0.0.1", port=int(os.environ.get("PORT", 5000)), debug=False)
