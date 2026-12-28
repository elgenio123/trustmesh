COMPOSE = docker compose --env-file .local/compose.env
.PHONY: demo stop logs test smoke impersonation fake-reviews bad-work browser-test recording verify fresh-check

demo:
	./scripts/demo.sh
stop:
	$(COMPOSE) stop
logs:
	$(COMPOSE) logs --tail=100

test:
	$(COMPOSE) exec -T backend pytest backend/tests -q
smoke:
	$(COMPOSE) exec -T backend python scripts/smoke.py
impersonation:
	$(COMPOSE) exec -T backend python scripts/scenario.py impersonation
fake-reviews:
	$(COMPOSE) exec -T backend python scripts/scenario.py fake-reviews
bad-work:
	$(COMPOSE) exec -T backend python scripts/scenario.py bad-work
browser-test:
	$(COMPOSE) --profile test run --build --rm browser-tests
recording:
	$(COMPOSE) --profile test run --build --rm -e TRUSTMESH_RECORD_TASK browser-tests node capture-demo.mjs
verify:
	./scripts/verify.sh

fresh-check:
	python3 scripts/fresh_check.py
