# The server of the chat page. Build it from the folder above:
#
#   docker build -f frontend/Dockerfile .
#
# Author: Animesh Kumar Dubey
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1

WORKDIR /code

COPY frontend/requirements.txt ./frontend/requirements.txt
RUN pip install --no-cache-dir -r frontend/requirements.txt

COPY people ./people
COPY frontend ./frontend

RUN useradd --system --uid 10001 --no-create-home app
USER 10001

EXPOSE 8080

CMD ["python", "-m", "uvicorn", "frontend.main:app", "--host", "0.0.0.0", "--port", "8080"]
