FROM python:3.12-alpine

LABEL maintainer="Jeroen Vermeylen <jeroen@vermeylen.org>"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1

WORKDIR /src
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt \
    && addgroup -S app && adduser -S -G app app

COPY ./src /src
USER app
EXPOSE 8000

CMD ["uvicorn", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "main:app"]
