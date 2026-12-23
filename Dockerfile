FROM python:3.12-slim
WORKDIR /app
COPY requirements.lock .
RUN pip install --no-cache-dir -r requirements.lock
COPY draft draft
COPY data data
COPY static static
COPY main.py ui.html ./
USER 65534
CMD ["python","-m","uvicorn","main:app","--host","0.0.0.0"]
