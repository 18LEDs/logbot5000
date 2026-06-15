.PHONY: up down logs build restart open dev

up:            ## Build + start logbot and the Datadog agent
	docker-compose up -d --build

down:          ## Stop and remove containers
	docker-compose down

restart:       ## Recreate the logbot container
	docker-compose up -d --build logbot

logs:          ## Tail the generated JSON logs
	docker-compose logs -f logbot

build:         ## Build the image only
	docker-compose build

open:          ## Open the control UI
	open http://localhost:$${UI_PORT:-8080}

dev:           ## Run the app locally without Docker (no Datadog agent)
	pip install -r requirements.txt && PORT=8080 python app/server.py
