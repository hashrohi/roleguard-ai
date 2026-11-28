# Hosted version of the RoleGuard screen (URL mode). Works on any host that runs a container.
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py targets.json ./
COPY roleguard ./roleguard
COPY scenarios ./scenarios
ENV PORT=8501
EXPOSE 8501
CMD streamlit run app.py --server.port $PORT --server.address 0.0.0.0 --server.headless true --browser.gatherUsageStats false
