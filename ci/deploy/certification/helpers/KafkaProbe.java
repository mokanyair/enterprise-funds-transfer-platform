import java.time.Duration;
import java.util.*;
import java.util.concurrent.TimeUnit;
import java.nio.charset.StandardCharsets;

import org.apache.kafka.clients.admin.*;
import org.apache.kafka.clients.consumer.*;
import org.apache.kafka.common.*;
import org.apache.kafka.common.header.Header;
import org.apache.kafka.common.serialization.StringDeserializer;

import com.fasterxml.jackson.databind.ObjectMapper;

/**
 * TEST Kafka certification.
 *
 * metadata: validate broker and topic availability.
 * offsets: capture partition offsets before a transfer.
 * consume: retrieve matching transfer events after posting.
 *
 * Uses manual partition assignment without committing offsets.
 */
public class KafkaProbe {

    private static final ObjectMapper JSON = new ObjectMapper();

    private static void require(boolean condition, String message) {
        if (!condition) {
            throw new IllegalStateException(message);
        }
    }

    private static String topic() {

        String value = System.getenv().getOrDefault(
            "FUNDS_OUTBOX_TOPIC", "funds.transfer.events"
        );

        require(
            value.matches("[A-Za-z0-9._-]{1,249}"),
            "Invalid topic"
        );

        return value;
    }

    private static Properties configuration() {

        String bootstrap = System.getenv(
            "FUNDS_KAFKA_BOOTSTRAP_SERVERS"
        );

        require(
            "127.0.0.1:9092".equals(bootstrap),
            "Unexpected TEST Kafka endpoint"
        );

        Properties properties = new Properties();

        properties.put("bootstrap.servers", bootstrap);
        properties.put("request.timeout.ms", "10000");
        properties.put("default.api.timeout.ms", "15000");
        properties.put("client.id", "banking-certification");

        return properties;
    }

    private static Object metadata() throws Exception {

        try (Admin admin = Admin.create(configuration())) {

            Collection<Node> brokers = admin.describeCluster()
                .nodes().get(15, TimeUnit.SECONDS);

            require(!brokers.isEmpty(), "No Kafka brokers");

            TopicDescription description = admin.describeTopics(
                List.of(topic())
            ).allTopicNames().get(15, TimeUnit.SECONDS).get(topic());

            require(description != null, "Required topic missing");

            require(
                !description.partitions().isEmpty(),
                "Topic has no partitions"
            );

            List<Map<String, Object>> partitions = new ArrayList<>();

            for (TopicPartitionInfo partition :
                 description.partitions()) {

                require(
                    partition.leader() != null
                    && partition.leader().id() >= 0,
                    "Partition leader unavailable"
                );

                require(
                    !partition.isr().isEmpty(),
                    "Partition has no in-sync replicas"
                );

                partitions.add(Map.of(
                    "partition", partition.partition(),
                    "leader", partition.leader().id(),
                    "replicas", partition.replicas().size(),
                    "in_sync_replicas", partition.isr().size()
                ));
            }

            return Map.of(
                "bootstrap_server", "127.0.0.1:9092",
                "topic", topic(),
                "broker_count", brokers.size(),
                "partitions", partitions
            );
        }
    }

    private static KafkaConsumer<String, String> consumer() {

        Properties properties = configuration();

        properties.put(
            ConsumerConfig.KEY_DESERIALIZER_CLASS_CONFIG,
            StringDeserializer.class.getName()
        );

        properties.put(
            ConsumerConfig.VALUE_DESERIALIZER_CLASS_CONFIG,
            StringDeserializer.class.getName()
        );

        properties.put(
            ConsumerConfig.ENABLE_AUTO_COMMIT_CONFIG, "false"
        );

        properties.put(
            ConsumerConfig.AUTO_OFFSET_RESET_CONFIG, "none"
        );

        return new KafkaConsumer<>(properties);
    }

    private static List<TopicPartition> partitions(
        KafkaConsumer<String, String> consumer
    ) {

        List<TopicPartition> result = new ArrayList<>();

        for (PartitionInfo info : consumer.partitionsFor(
            topic(), Duration.ofSeconds(15)
        )) {

            result.add(
                new TopicPartition(topic(), info.partition())
            );
        }

        require(!result.isEmpty(), "No topic partitions");

        return result;
    }

    private static Object offsets() {

        try (KafkaConsumer<String, String> consumer = consumer()) {

            Map<TopicPartition, Long> offsets =
                consumer.endOffsets(
                    partitions(consumer),
                    Duration.ofSeconds(15)
                );

            Map<String, Long> result = new TreeMap<>();

            offsets.forEach((partition, offset) ->
                result.put(
                    String.valueOf(partition.partition()),
                    offset
                )
            );

            return result;
        }
    }

    private static String header(
        ConsumerRecord<String, String> record,
        String name
    ) {

        Header header = record.headers().lastHeader(name);

        require(header != null, "Required event header missing");

        return new String(
            header.value(), StandardCharsets.UTF_8
        );
    }

    private static Object consume(
        String transferId,
        String offsetsJson,
        String expectedEventsJson
    ) throws Exception {

        require(
            UUID.fromString(transferId).toString().equals(transferId),
            "Invalid transfer identifier"
        );

        var expected = JSON.readTree(expectedEventsJson);

        require(
            expected.isArray() && !expected.isEmpty(),
            "Expected events required"
        );

        Set<String> eventIds = new HashSet<>();

        for (var event : expected) {

            String id = event.asText();

            require(
                UUID.fromString(id).toString().equals(id),
                "Invalid event identifier"
            );

            require(eventIds.add(id), "Duplicate expected event");
        }

        var startingOffsets = JSON.readTree(offsetsJson);

        require(startingOffsets.isObject(), "Invalid offset map");

        try (KafkaConsumer<String, String> consumer = consumer()) {

            List<TopicPartition> partitions = partitions(consumer);

            require(
                startingOffsets.size() == partitions.size(),
                "Topic partition configuration changed"
            );

            consumer.assign(partitions);

            for (TopicPartition partition : partitions) {

                var offset = startingOffsets.get(
                    String.valueOf(partition.partition())
                );

                require(
                    offset != null
                    && offset.isIntegralNumber()
                    && offset.canConvertToLong()
                    && offset.asLong() >= 0,
                    "Missing or invalid starting offset"
                );

                consumer.seek(partition, offset.asLong());
            }

            List<Map<String, Object>> events = new ArrayList<>();

            Set<String> received = new HashSet<>();

            long deadline = System.nanoTime()
                + TimeUnit.SECONDS.toNanos(60);

            while (System.nanoTime() < deadline) {

                var records = consumer.poll(
                    Duration.ofSeconds(1)
                );

                for (var record : records) {

                    if (!transferId.equals(record.key())) {
                        continue;
                    }

                    String eventId = header(record, "eventId");

                    if (!eventIds.contains(eventId)) {
                        continue;
                    }

                    Map<String, Object> event = new LinkedHashMap<>();

                    event.put("topic", record.topic());
                    event.put("partition", record.partition());
                    event.put("offset", record.offset());
                    event.put("key", record.key());
                    event.put("event_id", eventId);
                    event.put("event_type", header(record, "eventType"));
                    event.put("payload", JSON.readTree(record.value()));

                    events.add(event);
                    received.add(eventId);
                }

                if (received.containsAll(eventIds)) {
                    return events;
                }
            }

            throw new IllegalStateException(
                "Expected Kafka events not received"
            );
        }
    }

    public static void main(String[] args) {

        try {

            require(args.length > 0, "Operation required");

            Object result = switch (args[0]) {

                case "metadata" -> metadata();

                case "offsets" -> offsets();

                case "consume" -> {

                    require(
                        args.length == 4,
                        "Transfer ID, offsets and event IDs required"
                    );

                    yield consume(args[1], args[2], args[3]);
                }

                default -> throw new IllegalArgumentException(
                    "Unsupported Kafka operation"
                );
            };

            System.out.println(JSON.writeValueAsString(result));

        } catch (Exception exception) {

            System.err.println(
                "KAFKA_PROBE_FAILED: "
                + exception.getClass().getSimpleName()
            );

            System.exit(1);
        }
    }
}
