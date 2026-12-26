# Python 3 sidecar for the Aria 2 observation stack: tails the Python 2
# testserver's spool file and ships every exchange into the house MongoDB
# (the testserver cannot speak the MongoDB 8.0 wire protocol itself).
FROM python:3.12-slim
RUN pip install --no-cache-dir pymongo
ADD record.py /opt/
CMD ["python3", "/opt/record.py"]