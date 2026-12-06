"""Kinds and statuses. Stored as plain strings (see `base.kind`), so adding a value is code-only."""

from enum import StrEnum


class Relation(StrEnum):
    SELF = "self"
    SPOUSE = "spouse"
    CHILD = "child"
    PARENT = "parent"
    SIBLING = "sibling"
    OTHER = "other"


class RiskProfile(StrEnum):
    CONSERVATIVE = "conservative"
    MODERATE = "moderate"
    AGGRESSIVE = "aggressive"


class InstitutionKind(StrEnum):
    BANK = "bank"
    BROKER = "broker"
    AMC = "amc"
    RTA = "rta"
    DEPOSITORY = "depository"
    INSURER = "insurer"
    EMPLOYER = "employer"
    PENSION_FUND = "pension_fund"
    NBFC = "nbfc"
    PLATFORM = "platform"
    GOVERNMENT = "government"
    OTHER = "other"


class AccountKind(StrEnum):
    SAVINGS = "savings"
    CURRENT = "current"
    CREDIT_CARD = "credit_card"
    WALLET = "wallet"
    CASH = "cash"
    LOAN = "loan"
    DEMAT = "demat"
    MF_FOLIO = "mf_folio"
    NPS = "nps"
    EPF = "epf"
    PPF = "ppf"
    FIXED_DEPOSIT = "fixed_deposit"
    RECURRING_DEPOSIT = "recurring_deposit"
    BOND_PLATFORM = "bond_platform"
    INSURANCE = "insurance"
    PROPERTY = "property"
    GOLD = "gold"
    OTHER = "other"


class CategoryKind(StrEnum):
    EXPENSE = "expense"
    INCOME = "income"
    TRANSFER = "transfer"
    INVESTMENT = "investment"


class CategorySource(StrEnum):
    RULE = "rule"
    MERCHANT = "merchant"  # from the merchant's remembered category
    MATCH = "match"  # transfer between your accounts / investment cash flow, found by matching
    AI = "ai"
    USER = "user"
    IMPORT = "import"


class PaymentMethod(StrEnum):
    UPI = "upi"
    CARD = "card"
    NETBANKING = "netbanking"
    NEFT = "neft"
    IMPS = "imps"
    RTGS = "rtgs"
    NACH = "nach"
    ATM = "atm"
    CASH = "cash"
    CHEQUE = "cheque"
    WALLET = "wallet"
    OTHER = "other"


class FollowUpStatus(StrEnum):
    PENDING = "pending"
    DONE = "done"
    CANCELLED = "cancelled"


class AssetClass(StrEnum):
    EQUITY = "equity"
    DEBT = "debt"
    HYBRID = "hybrid"
    GOLD = "gold"
    REAL_ESTATE = "real_estate"
    CASH = "cash"
    ALTERNATIVE = "alternative"
    OTHER = "other"


class InstrumentKind(StrEnum):
    MUTUAL_FUND = "mutual_fund"
    STOCK = "stock"
    ETF = "etf"
    BOND = "bond"
    GOVERNMENT_SECURITY = "government_security"
    SGB = "sgb"
    REIT = "reit"
    INVIT = "invit"
    NPS_SCHEME = "nps_scheme"
    FIXED_DEPOSIT = "fixed_deposit"
    RECURRING_DEPOSIT = "recurring_deposit"
    PPF = "ppf"
    EPF = "epf"
    INSURANCE = "insurance"
    PROPERTY = "property"
    GOLD = "gold"
    CRYPTO = "crypto"
    INDEX = "index"
    FX = "fx"
    OTHER = "other"


class InvestmentTxnKind(StrEnum):
    BUY = "buy"
    SELL = "sell"
    SIP = "sip"
    SWITCH_IN = "switch_in"
    SWITCH_OUT = "switch_out"
    DIVIDEND_PAYOUT = "dividend_payout"
    DIVIDEND_REINVEST = "dividend_reinvest"
    INTEREST = "interest"
    COUPON = "coupon"
    PRINCIPAL_REPAYMENT = "principal_repayment"
    MATURITY = "maturity"
    CONTRIBUTION = "contribution"
    WITHDRAWAL = "withdrawal"
    BONUS = "bonus"
    SPLIT = "split"
    MERGER_IN = "merger_in"
    MERGER_OUT = "merger_out"
    GIFT_IN = "gift_in"
    GIFT_OUT = "gift_out"
    CHARGE = "charge"
    TAX = "tax"
    REVERSAL = "reversal"
    OTHER = "other"


class GoalKind(StrEnum):
    EMERGENCY = "emergency"
    RETIREMENT = "retirement"
    HOUSE = "house"
    EDUCATION = "education"
    MARRIAGE = "marriage"
    VEHICLE = "vehicle"
    TRAVEL = "travel"
    WEALTH = "wealth"
    CUSTOM = "custom"


class GoalStatus(StrEnum):
    ACTIVE = "active"
    ACHIEVED = "achieved"
    PAUSED = "paused"
    ABANDONED = "abandoned"


class RecurringKind(StrEnum):
    BILL = "bill"
    SUBSCRIPTION = "subscription"
    SIP = "sip"
    EMI = "emi"
    PREMIUM = "premium"
    SALARY = "salary"
    RENT = "rent"
    DEPOSIT_MATURITY = "deposit_maturity"
    OTHER = "other"


class Frequency(StrEnum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    HALF_YEARLY = "half_yearly"
    YEARLY = "yearly"
    ONCE = "once"


class ImportedFileKind(StrEnum):
    CAS = "cas"
    NPS_STATEMENT = "nps_statement"
    EPF_PASSBOOK = "epf_passbook"
    PPF_STATEMENT = "ppf_statement"
    BANK_STATEMENT = "bank_statement"
    CSV_EXPORT = "csv_export"
    OTHER = "other"


class MessageRole(StrEnum):
    USER = "user"
    ASSISTANT = "assistant"
    SYSTEM = "system"
    TOOL = "tool"


class DocumentKind(StrEnum):
    STATEMENT_SUMMARY = "statement_summary"
    FACTSHEET = "factsheet"
    TAX_RULE = "tax_rule"
    POLICY = "policy"
    NOTE = "note"
    ARTICLE = "article"
    REPORT = "report"
    OTHER = "other"


class FactKind(StrEnum):
    PROFILE = "profile"
    PREFERENCE = "preference"
    CONSTRAINT = "constraint"
    GOAL = "goal"
    LIFE_EVENT = "life_event"
    OTHER = "other"


class FactSource(StrEnum):
    USER = "user"
    INFERRED = "inferred"


class AgentTrigger(StrEnum):
    SCHEDULE = "schedule"
    MANUAL = "manual"
    EVENT = "event"
    CHAT = "chat"


class RunStatus(StrEnum):
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"


class InsightKind(StrEnum):
    ALERT = "alert"
    SUGGESTION = "suggestion"
    RECOMMENDATION = "recommendation"
    REPORT = "report"


class Severity(StrEnum):
    INFO = "info"
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class InsightStatus(StrEnum):
    NEW = "new"
    SEEN = "seen"
    ACCEPTED = "accepted"
    DISMISSED = "dismissed"
    DONE = "done"


class NotificationChannel(StrEnum):
    TELEGRAM = "telegram"
    EMAIL = "email"
    PUSH = "push"


class DeliveryStatus(StrEnum):
    PENDING = "pending"
    SENT = "sent"
    FAILED = "failed"
