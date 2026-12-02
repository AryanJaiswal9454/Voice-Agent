# One container serves everything: the web app, the API and the live voice WebSocket, all from one address.
FROM node:20-alpine AS web
WORKDIR /web
COPY frontend/package.json ./
RUN npm install
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt
COPY backend/main.py backend/livecore.py ./
COPY --from=web /web/dist ./static
ENV PORT=10000
EXPOSE 10000
# Render (and most hosts) tell the app which port to use through $PORT
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-10000}"]
