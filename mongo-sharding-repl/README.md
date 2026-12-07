# MongoDB с двумя шардами

В compose.yaml создаются:
- конфиг сервер для хранения состояний каждой из бд Монго
- каждый из двух шардов с двумя репликами в каждом
- сервис mongos для маршрутизации запросов по хэшу userId
- сервис инициализации шардинга
- приложение pymongo_api

В каждом шарде три голосующих узла с данными. Когда primary недоступен, два оставшихся узла могут выбрать новый. 
pymongo-api обращается к MongoDB через `mongos`. Один config server хранит метаданные кластера.

Для somedb.helloDoc pymongo-api вычисляет остаток от деления хеша MongoDB от userId на 2 и сохраняет его в поле bucket как 0 или 1. Зоны MongoDB закрепляют bucket = 0 за shard1, а bucket = 1 за shard2. Если в POST пропущен userId, API использует строковый идентификатор новой записи.

## Запуск

Из каталога `sharding-repl-cache`:

```bash
docker compose up --build -d
```

Сервис `sharding-init` настраивает replica set и зоны перед запуском pymongo-api. Если `somedb.helloDoc` уже шардирована по прежнему ключу `{userId: "hashed"}`, настройка заполняет `bucket` у старых документов и меняет ключ шардирования.

Проект доступен по адресу [localhost:8080/docs](http://localhost:8080/docs). Добавить запись:

```bash
curl -fsS http://localhost:8080/helloDoc/users \
  -H 'Content-Type: application/json' \
  -d '{"userId":42,"age":20,"name":"Ada"}'
```

Заполнение коллекции 1000 тестовыми документами: `./scripts/mongo-init.sh`.

## Выборка

Вывод числа документов в каждом шарде:
```bash
sudo docker compose exec -T mongos mongosh --quiet somedb --eval '
  printjson(db.helloDoc.aggregate([
    { $collStats: { count: {} } },
    { $project: { shard: 1, count: 1 } }
  ]).toArray())
'
```