import { http } from "./http";
import type { AccountList, Balance, Statement, TransferPage, TransferStatus } from "./types";

export const accountsApi = {
  async list(): Promise<AccountList> {
    const { data } = await http.get<AccountList>("/accounts");
    return data;
  },

  async balance(accountId: string): Promise<Balance> {
    const { data } = await http.get<Balance>(`/accounts/${encodeURIComponent(accountId)}/balance`);
    return data;
  },

  async history(
    accountId: string,
    params: { page?: number; size?: number; status?: TransferStatus },
  ): Promise<TransferPage> {
    const { data } = await http.get<TransferPage>(`/accounts/${encodeURIComponent(accountId)}/transfers`, {
      params,
    });
    return data;
  },

  /** `from`/`to` are inclusive YYYY-MM-DD dates, read in the bank's statement time zone (S2). */
  async statement(accountId: string, from: string, to: string): Promise<Statement> {
    const { data } = await http.get<Statement>(`/accounts/${encodeURIComponent(accountId)}/statement`, {
      params: { from, to },
    });
    return data;
  },
};
