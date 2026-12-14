FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    ONEBRAIN_HOME=/data/onebrain

COPY pyproject.toml README.md SPEC.md ./
COPY src ./src
COPY skills ./skills

RUN pip install --no-cache-dir .

VOLUME ["/data/onebrain"]
EXPOSE 8765

ENTRYPOINT ["onebrain"]
CMD ["serve", "--host", "0.0.0.0", "--port", "8765"]
