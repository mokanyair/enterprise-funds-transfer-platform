package com.enterprise.funds.transfer.web;

import com.enterprise.funds.transfer.domain.Actor;
import com.enterprise.funds.transfer.service.StatementService;
import com.enterprise.funds.transfer.web.dto.StatementDto;
import jakarta.validation.constraints.Pattern;
import java.time.LocalDate;
import org.springframework.format.annotation.DateTimeFormat;
import org.springframework.http.CacheControl;
import org.springframework.http.MediaType;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

/** Implements openapi/statements/statements-v1.yaml. Thin: all rules live in the service. */
@RestController
@RequestMapping(path = "/api/v1/accounts", produces = MediaType.APPLICATION_JSON_VALUE)
public class StatementsController {

    private static final String ACCOUNT_ID = "^[A-Za-z0-9_-]{1,32}$";

    private final StatementService statements;

    public StatementsController(StatementService statements) {
        this.statements = statements;
    }

    @GetMapping("/{accountId}/statement")
    public ResponseEntity<StatementDto> statement(
            Actor actor,
            @PathVariable @Pattern(regexp = ACCOUNT_ID) String accountId,
            @RequestParam @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate from,
            @RequestParam @DateTimeFormat(iso = DateTimeFormat.ISO.DATE) LocalDate to) {
        return ResponseEntity.ok().cacheControl(CacheControl.noStore())
                .body(statements.statement(actor, accountId, from, to, CorrelationIdFilter.current()));
    }
}
