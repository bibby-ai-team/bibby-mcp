FROM python:3.12-slim

# TeX is optional: build with --build-arg WITH_TEX=1 to enable compile_latex and paper_review.
ARG WITH_TEX=0
RUN if [ "$WITH_TEX" = "1" ]; then \
      apt-get update && apt-get install -y --no-install-recommends \
        texlive-latex-base texlive-latex-extra texlive-fonts-recommended poppler-utils \
      && rm -rf /var/lib/apt/lists/*; \
    fi

WORKDIR /app
COPY . /app

ENV PYTHONUNBUFFERED=1
EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=5s \
  CMD python3 -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8765/health',timeout=3)"

CMD ["python3", "server.py", "--http", "--host", "0.0.0.0", "--port", "8765"]
