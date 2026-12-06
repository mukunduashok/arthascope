/** What an account is called on screen: the user's nickname, else the name from the statements. */
export const accountLabel = (a: { name: string; nickname: string | null }): string => a.nickname ?? a.name;
