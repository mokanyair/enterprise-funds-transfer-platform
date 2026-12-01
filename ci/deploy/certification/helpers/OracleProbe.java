import java.sql.*;
import java.util.*;
import java.math.BigDecimal;
import com.fasterxml.jackson.databind.ObjectMapper;

/**
 * Read-only Oracle certification queries.
 * Credentials are inherited through the process environment.
 */
public class OracleProbe {

    private static final ObjectMapper JSON = new ObjectMapper();

    private static String env(String name) {
        String value = System.getenv(name);
        if (value == null || value.isBlank()) {
            throw new IllegalArgumentException(
                "Missing configuration: " + name
            );
        }
        return value;
    }

    private static List<Map<String, Object>> query(
        Connection connection,
        String sql,
        String... parameters
    ) throws SQLException {

        try (PreparedStatement statement =
                 connection.prepareStatement(sql)) {

            statement.setQueryTimeout(15);
            statement.setMaxRows(100);

            for (int i = 0; i < parameters.length; i++) {
                statement.setString(i + 1, parameters[i]);
            }

            try (ResultSet rs = statement.executeQuery()) {

                List<Map<String, Object>> rows = new ArrayList<>();
                ResultSetMetaData metadata = rs.getMetaData();

                while (rs.next()) {

                    Map<String, Object> row = new LinkedHashMap<>();

                    for (int i = 1; i <= metadata.getColumnCount(); i++) {

                        Object value = rs.getObject(i);

                        if (value instanceof Clob clob) {
                            value = clob.getSubString(
                                1, Math.toIntExact(clob.length())
                            );
                        } else if (value instanceof BigDecimal decimal) {
                            value = decimal.toPlainString();
                        } else if (value != null) {
                            value = value.toString();
                        }

                        row.put(
                            metadata.getColumnLabel(i).toLowerCase(
                                Locale.ROOT
                            ),
                            value
                        );
                    }

                    rows.add(row);
                }

                return rows;
            }
        }
    }

    public static void main(String[] args) {

        try {

            if (args.length == 0) {
                throw new IllegalArgumentException("Operation required");
            }

            if (!env("FUNDS_DB_URL").equals(
                "jdbc:oracle:thin:@//10.30.21.63:1521/FREEPDB1"
            ) || !env("FUNDS_DB_USER").equals("FUNDS_APP")
              || !env("FUNDS_DB_SCHEMA").equals("FUNDS_OWNER")) {

                throw new IllegalArgumentException(
                    "Unexpected TEST database configuration"
                );
            }

            DriverManager.setLoginTimeout(10);

            Properties properties = new Properties();
            properties.setProperty("user", env("FUNDS_DB_USER"));
            properties.setProperty("password", env("FUNDS_DB_PASSWORD"));
            properties.setProperty("oracle.net.CONNECT_TIMEOUT", "5000");
            properties.setProperty("oracle.jdbc.ReadTimeout", "20000");

            try (Connection connection = DriverManager.getConnection(
                env("FUNDS_DB_URL"), properties
            )) {

                connection.setAutoCommit(false);

                try (Statement statement = connection.createStatement()) {
                    statement.execute(
                        "ALTER SESSION SET CURRENT_SCHEMA = FUNDS_OWNER"
                    );
                    statement.execute("SET TRANSACTION READ ONLY");
                }

                Object result;

                switch (args[0]) {

                    case "identity" -> result = query(connection, """
                        SELECT
                            SYS_CONTEXT('USERENV','SESSION_USER')
                                AS SESSION_USER,
                            SYS_CONTEXT('USERENV','CURRENT_SCHEMA')
                                AS CURRENT_SCHEMA,
                            SYS_CONTEXT('USERENV','CON_NAME')
                                AS CONTAINER_NAME
                        FROM DUAL
                        """);

                    case "accounts" -> {

                        if (args.length != 3) {
                            throw new IllegalArgumentException(
                                "Two account numbers required"
                            );
                        }

                        result = query(connection, """
                            SELECT
                                a.ACCOUNT_NUMBER,
                                RAWTOHEX(a.ACCOUNT_ID) AS ACCOUNT_ID,
                                RAWTOHEX(a.CUSTOMER_ID) AS CUSTOMER_ID,
                                a.CURRENCY,
                                a.STATUS,
                                b.AVAILABLE_BALANCE,
                                b.LEDGER_BALANCE,
                                b.VERSION
                            FROM ACCOUNTS a
                            JOIN ACCOUNT_BALANCES b
                              ON a.ACCOUNT_ID = b.ACCOUNT_ID
                            WHERE a.ACCOUNT_NUMBER IN (?, ?)
                            ORDER BY a.ACCOUNT_NUMBER
                            """, args[1], args[2]);
                    }

                    case "transfer" -> result = query(connection, """
                        SELECT
                            RAWTOHEX(t.TRANSFER_ID) AS TRANSFER_ID,
                            s.ACCOUNT_NUMBER AS SOURCE_ACCOUNT,
                            d.ACCOUNT_NUMBER AS DESTINATION_ACCOUNT,
                            t.AMOUNT,
                            t.CURRENCY,
                            t.STATUS,
                            t.REFERENCE,
                            RAWTOHEX(t.CREATED_BY_USER_ID)
                                AS CREATED_BY_USER_ID
                        FROM TRANSFERS t
                        JOIN ACCOUNTS s
                          ON s.ACCOUNT_ID = t.SOURCE_ACCOUNT_ID
                        JOIN ACCOUNTS d
                          ON d.ACCOUNT_ID = t.DESTINATION_ACCOUNT_ID
                        WHERE t.TRANSFER_ID = HEXTORAW(?)
                        """, uuidHex(args[1]));

                    case "ledger" -> result = query(connection, """
                        SELECT
                            RAWTOHEX(e.ENTRY_ID) AS ENTRY_ID,
                            a.ACCOUNT_NUMBER,
                            e.SIDE,
                            e.AMOUNT,
                            e.ENTRY_POSITION,
                            e.BALANCE_AFTER
                        FROM LEDGER_ENTRIES e
                        JOIN ACCOUNTS a
                          ON a.ACCOUNT_ID = e.ACCOUNT_ID
                        WHERE e.TRANSFER_ID = HEXTORAW(?)
                        ORDER BY e.ENTRY_POSITION
                        """, uuidHex(args[1]));

                    case "outbox" -> result = query(connection, """
                        SELECT
                            RAWTOHEX(EVENT_ID) AS EVENT_ID,
                            EVENT_TYPE,
                            PAYLOAD,
                            STATUS,
                            ATTEMPTS,
                            TO_CHAR(PUBLISHED_AT,
                                'YYYY-MM-DD"T"HH24:MI:SS.FF3TZH:TZM')
                                AS PUBLISHED_AT
                        FROM OUTBOX_EVENTS
                        WHERE TRANSFER_ID = HEXTORAW(?)
                        ORDER BY CREATED_AT
                        """, uuidHex(args[1]));

                    case "reference-count" -> result = query(connection, """
                        SELECT COUNT(*) AS TRANSFER_COUNT
                        FROM TRANSFERS
                        WHERE REFERENCE = ?
                        """, args[1]);

                    case "customer" -> result = query(connection, """
                        SELECT
                            RAWTOHEX(USER_ID) AS USER_ID,
                            RAWTOHEX(CUSTOMER_ID) AS CUSTOMER_ID,
                            ROLE,
                            STATUS
                        FROM APP_USERS
                        WHERE IDP_SUBJECT = ?
                        """, args[1]);

                    default -> throw new IllegalArgumentException(
                        "Unsupported Oracle operation"
                    );
                }

                connection.rollback();

                System.out.println(JSON.writeValueAsString(result));
            }

        } catch (Exception exception) {

            // Do not print credentials, SQL parameters or stack traces.
            System.err.println(
                "ORACLE_PROBE_FAILED: "
                + exception.getClass().getSimpleName()
            );

            System.exit(1);
        }
    }

    private static String uuidHex(String value) {
        return UUID.fromString(value).toString().replace("-", "");
    }
}
