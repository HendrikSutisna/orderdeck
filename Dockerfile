FROM python:3.12-slim
WORKDIR /app
COPY orderdeck.py .
ENTRYPOINT ["python3", "orderdeck.py"]
CMD ["--help"]
