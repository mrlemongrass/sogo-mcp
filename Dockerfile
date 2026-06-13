FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY server.py .

# Explicitly define the port the container listens on
EXPOSE 8000

# Bind to 0.0.0.0 so it's accessible from outside the container
CMD ["fastmcp", "run", "server.py", "--transport", "sse", "--port", "8000", "--host", "0.0.0.0"]
