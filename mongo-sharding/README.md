# MongoDB с двумя шардами

В compose.yaml создаются:
- каждый из двух шардов
- приложение pymongo_api

Для somedb.helloDoc pymongo-api вычисляет остаток от деления хеша MongoDB от userId на 2 и сохраняет его в поле bucket как 0 или 1. Зоны MongoDB закрепляют bucket = 0 за shard1, а bucket = 1 за shard2. Если в POST пропущен userId, API использует строковый идентификатор новой записи.

## Запуск

```bash
sudo docker compose up --build -d
```
Заполнить коллекцию helloDoc 1000 тестовыми документами: 
```bash
./scripts/mongo-init.sh
```

Проект доступен по адресу [localhost:8080/docs](http://localhost:8080/docs). 

## Выборка

Вывод числа документов в каждом шарде:
```bash
for shard in shard1 shard2; do   printf '%s: ' "$shard";   sudo docker compose -f compose.yaml exec -T "$shard"     mongosh --quiet somedb --eval 'print(db.helloDoc.countDocuments({}))'; done
```