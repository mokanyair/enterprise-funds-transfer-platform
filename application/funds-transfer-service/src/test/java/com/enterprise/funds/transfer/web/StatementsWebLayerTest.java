package com.enterprise.funds.transfer.web;

import static org.hamcrest.Matchers.hasSize;
import static org.hamcrest.Matchers.nullValue;
import static org.mockito.ArgumentMatchers.any;
import static org.mockito.ArgumentMatchers.anyString;
import static org.mockito.ArgumentMatchers.eq;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;
import static org.springframework.security.test.web.servlet.request.SecurityMockMvcRequestPostProcessors.jwt;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.header;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.jsonPath;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.status;

import com.enterprise.funds.transfer.config.FundsProperties;
import com.enterprise.funds.transfer.domain.Actor;
import com.enterprise.funds.transfer.domain.ApiException;
import com.enterprise.funds.transfer.domain.ErrorCode;
import com.enterprise.funds.transfer.domain.Role;
import com.enterprise.funds.transfer.persistence.UserRepository;
import com.enterprise.funds.transfer.security.ActorResolver;
import com.enterprise.funds.transfer.security.SecurityConfig;
import com.enterprise.funds.transfer.service.StatementService;
import com.enterprise.funds.transfer.web.dto.StatementDto;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDate;
import java.util.List;
import java.util.Optional;
import java.util.UUID;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.context.properties.EnableConfigurationProperties;
import org.springframework.boot.test.autoconfigure.web.servlet.WebMvcTest;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Import;
import org.springframework.security.oauth2.jwt.JwtDecoder;
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.request.RequestPostProcessor;

/** HTTP contract of openapi/statements/statements-v1.yaml without a database. */
@WebMvcTest(controllers = StatementsController.class)
@Import({SecurityConfig.class, GlobalExceptionHandler.class, ErrorFactory.class, CorrelationIdFilter.class,
        WebConfig.class, ActorResolver.class, StatementsWebLayerTest.TestBeans.class})
@EnableConfigurationProperties(FundsProperties.class)
@TestPropertySource(properties = {
        "FUNDS_DB_URL=jdbc:none", "FUNDS_DB_USER=x", "FUNDS_DB_PASSWORD=x",
        "FUNDS_JWT_ISSUER_URI=https://issuer.invalid/"})
class StatementsWebLayerTest {

    static class TestBeans {
        @Bean Clock clock() { return Clock.systemUTC(); }
    }

    private static final String URL = "/api/v1/accounts/ACC001/statement";

    @Autowired MockMvc mvc;
    @MockitoBean StatementService statements;
    @MockitoBean UserRepository users;
    @MockitoBean JwtDecoder jwtDecoder;

    private final StatementDto dto = new StatementDto("ACC001", "USD", LocalDate.parse("2026-10-01"),
            LocalDate.parse("2026-10-31"), "UTC", Instant.parse("2026-10-01T00:00:00Z"),
            Instant.parse("2026-11-01T00:00:00Z"), "1000.00", "1225.00", "250.00", "25.00", 1, 1,
            Instant.parse("2026-11-05T12:00:00Z"), List.of(
                    new StatementDto.Line(Instant.parse("2026-10-03T10:15:30.123Z"), "01928f4e-7a1c-7d0e-9b53-6c8f2a1d7e90",
                            "CREDIT", "250.00", "1250.00", "ACC002", null)));

    @BeforeEach
    void knownUser() {
        when(users.findActiveBySubject("sub-1"))
                .thenReturn(Optional.of(new Actor(UUID.randomUUID(), Role.CUSTOMER, UUID.randomUUID())));
    }

    private static RequestPostProcessor asUser() {
        return jwt().jwt(j -> j.subject("sub-1"));
    }

    @Test
    void isA200NoStoreWithTheContractShape() throws Exception {
        when(statements.statement(any(), eq("ACC001"), eq(LocalDate.parse("2026-10-01")), eq(LocalDate.parse("2026-10-31")),
                anyString())).thenReturn(dto);
        mvc.perform(get(URL + "?from=2026-10-01&to=2026-10-31").with(asUser()))
                .andExpect(status().isOk())
                .andExpect(header().string("Cache-Control", "no-store"))
                .andExpect(header().exists("X-Correlation-Id"))
                .andExpect(jsonPath("$.length()").value(15))
                .andExpect(jsonPath("$.from").value("2026-10-01"))
                .andExpect(jsonPath("$.periodEnd").value("2026-11-01T00:00:00Z"))
                .andExpect(jsonPath("$.openingBalance").value("1000.00"))
                .andExpect(jsonPath("$.lines", hasSize(1)))
                .andExpect(jsonPath("$.lines[0].length()").value(7))
                .andExpect(jsonPath("$.lines[0].direction").value("CREDIT"))
                .andExpect(jsonPath("$.lines[0].reversalOf").value(nullValue()));
    }

    @Test
    void missingOrMalformedDatesAndBadAccountIdsAre400AndNeverReachTheService() throws Exception {
        for (String url : List.of(URL + "?from=2026-10-01", URL + "?to=2026-10-31", URL,
                URL + "?from=2026-10-01&to=31/10/2026", URL + "?from=2026-02-30&to=2026-03-01",
                "/api/v1/accounts/bad$id/statement?from=2026-10-01&to=2026-10-31")) {
            mvc.perform(get(url).with(asUser()))
                    .andExpect(status().isBadRequest())
                    .andExpect(header().exists("X-Correlation-Id"))
                    .andExpect(jsonPath("$.code").value("INVALID_REQUEST"));
        }
        verifyNoInteractions(statements);
    }

    @Test
    void tooManyEntriesIs422WithItsOwnCode() throws Exception {
        when(statements.statement(any(), any(), any(), any(), anyString()))
                .thenThrow(new ApiException(ErrorCode.STATEMENT_TOO_LARGE));
        mvc.perform(get(URL + "?from=2026-01-01&to=2026-10-31").with(asUser()))
                .andExpect(status().isUnprocessableEntity())
                .andExpect(jsonPath("$.code").value("STATEMENT_TOO_LARGE"))
                .andExpect(jsonPath("$.message").value("The statement has too many entries. Choose a shorter date range."));
    }

    @Test
    void anInvisibleAccountIs404() throws Exception {
        when(statements.statement(any(), any(), any(), any(), anyString())).thenThrow(new ApiException(ErrorCode.NOT_FOUND));
        mvc.perform(get(URL + "?from=2026-10-01&to=2026-10-31").with(asUser()))
                .andExpect(status().isNotFound())
                .andExpect(jsonPath("$.code").value("NOT_FOUND"));
    }

    @Test
    void anonymousIs401() throws Exception {
        mvc.perform(get(URL + "?from=2026-10-01&to=2026-10-31")).andExpect(status().isUnauthorized());
        verifyNoInteractions(statements);
    }
}
