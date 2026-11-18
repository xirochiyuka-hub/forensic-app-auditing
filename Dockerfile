FROM python:3.11-slim

RUN apt-get update && apt-get install -y ffmpeg && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
RUN playwright install --with-deps chromium

COPY main.py .
COPY upgrade_stage1.py .
COPY upgrade_stage1_visuals.py .
COPY upgrade_stage2.py .
COPY upgrade_complete_6_stages.py .
RUN python upgrade_stage1.py && python upgrade_stage1_visuals.py && python upgrade_stage2.py
RUN python -u upgrade_complete_6_stages.py || (python -c "import traceback, upgrade_complete_6_stages; upgrade_complete_6_stages.main()" ; exit 1)

CMD ["python", "main.py"]
