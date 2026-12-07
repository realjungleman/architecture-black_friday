const replicaSets = {
  'config-rs': ['config:27017'],
  shard1: ['shard1-1:27017', 'shard1-2:27017', 'shard1-3:27017'],
  shard2: ['shard2-1:27017', 'shard2-2:27017', 'shard2-3:27017'],
};

for (const [name, members] of Object.entries(replicaSets)) {

  const seed = connect(`mongodb://${members[0]}/admin?directConnection=true`);
  const currentName = seed.hello().setName;
  if (!currentName) {
    const config = { _id: name, members: members.map((host, _id) => ({ _id, host })) };
    if (name === 'config-rs') config.configsvr = true;
    seed.runCommand({ replSetInitiate: config });
  } else if (currentName !== name) {
    throw new Error(`Expected replica set ${name} on ${members[0]}, found ${currentName}`);
  }

  const primary = connect(`mongodb://${members.join(',')}/admin?replicaSet=${name}&directConnection=false&serverSelectionTimeoutMS=60000`);
  primary.runCommand({ ping: 1 });
}

const admin = connect('mongodb://mongos:27017/admin?serverSelectionTimeoutMS=60000');
const { shards } = admin.runCommand({ listShards: 1 });
for (const name of ['shard1', 'shard2']) {
  if (!shards.some(shard => shard._id === name)) {
    admin.runCommand({ addShard: `${name}/${replicaSets[name].join(',')}`, name });
  }
}

const database = process.env.MONGODB_DATABASE_NAME;
const collection = process.env.MONGODB_COLLECTION_NAME;
const namespace = `${database}.${collection}`;
const users = admin.getSiblingDB(database).getCollection(collection);
const metadata = admin.getSiblingDB('config').collections.findOne({ _id: namespace });
const currentKey = metadata?.unsplittable ? null : metadata?.key;
const key = { bucket: 1, _id: 1 };
const boundary = { bucket: 1, _id: new MinKey() };
const zones = [
  { min: { bucket: new MinKey(), _id: new MinKey() }, max: boundary, zone: 'even' },
  { min: boundary, max: { bucket: new MaxKey(), _id: new MaxKey() }, zone: 'odd' },
];
admin.runCommand({ addShardToZone: 'shard1', zone: 'even' });
admin.runCommand({ addShardToZone: 'shard2', zone: 'odd' });

if (!currentKey || EJSON.stringify(currentKey) !== EJSON.stringify(key)) {
  if (currentKey && EJSON.stringify(currentKey) !== EJSON.stringify({ userId: 'hashed' })) {
    throw new Error(`Unexpected shard key for ${namespace}: ${EJSON.stringify(currentKey)}`);
  }
  const populated = users.findOne() !== null;
  if (populated) {
    const userId = { $ifNull: ['$userId', { $toString: '$_id' }] };
    const bucket = { $abs: { $mod: [{ $toHashedIndexKey: userId }, 2] } };
    users.updateMany({}, [{ $set: { bucket } }], { writeConcern: { w: 'majority' } });
  }

  if (currentKey) {
    admin.runCommand({ reshardCollection: namespace, key, zones, numInitialChunks: 1 });
  } else {
    for (const range of zones) {
      admin.runCommand({ updateZoneKeyRange: namespace, ...range });
    }
    if (populated) users.createIndex(key);
    admin.runCommand({ shardCollection: namespace, key });
  }
}

const deadline = Date.now() + 120000;
let status = admin.runCommand({ balancerCollectionStatus: namespace });
while (!status.balancerCompliant && Date.now() < deadline) {
  sleep(1000);
  status = admin.runCommand({ balancerCollectionStatus: namespace });
}
if (!status.balancerCompliant) {
  throw new Error(`Collection ${namespace} is not balanced: ${status.firstComplianceViolation}`);
}
