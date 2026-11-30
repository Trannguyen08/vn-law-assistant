.PHONY: install dev test build up down

install:
	cd backend && python -m venv .venv && .venv/bin/pip install -r requirements.txt
	cd frontend && npm install

dev:
	bash run.sh

test:
	cd backend && .venv/bin/pytest tests -v

build:
	cd frontend && npm run build

up:
	docker-compose up --build -d

down:
	docker-compose down
