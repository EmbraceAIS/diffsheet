/** Offline mock purchase services. Same catalog and failure as Classic. */

export const SUPPLIERS: Record<
  string,
  { quote: number; slot: string; item: string }
> = {
  northwind: { quote: 46000, slot: "friday", item: "pump-kit" },
  contoso: { quote: 48500, slot: "monday", item: "pump-kit" },
  fabrikam: { quote: 52000, slot: "friday", item: "pump-kit" },
};

export class ServiceError extends Error {
  reason: string;
  constructor(message: string, reason: string) {
    super(message);
    this.name = "ServiceError";
    this.reason = reason;
  }
}

export class PurchaseServices {
  held: { supplier: string; slot: string } | null = null;
  paid: { supplier: string; amount: number } | null = null;
  confirmAttempts = 0;
  emailsSent = 0;

  list(): { supplier: string; slot: string; item: string }[] {
    return Object.entries(SUPPLIERS).map(([supplier, val]) => ({
      supplier,
      slot: val.slot,
      item: val.item,
    }));
  }

  quote(supplier: string): {
    supplier: string;
    amount: number;
    currency: string;
    slot: string;
  } {
    const info = this.requireSupplier(supplier);
    return {
      supplier: supplier.trim().toLowerCase(),
      amount: info.quote,
      currency: "INR",
      slot: info.slot,
    };
  }

  hold(supplier: string, slot: string): { held: true; supplier: string; slot: string } {
    const name = supplier.trim().toLowerCase();
    const info = this.requireSupplier(name);
    if (slot !== info.slot) {
      throw new ServiceError(`${name} has no slot ${JSON.stringify(slot)}`, "no-slot");
    }
    this.held = { supplier: name, slot };
    return { held: true, ...this.held };
  }

  pay(supplier: string, amount: number): {
    paid: true;
    supplier: string;
    amount: number;
    currency: string;
  } {
    const name = supplier.trim().toLowerCase();
    const info = this.requireSupplier(name);
    if (this.held === null || this.held.supplier !== name) {
      throw new ServiceError("hold a slot before paying", "no-hold");
    }
    if (amount !== info.quote) {
      throw new ServiceError(
        `amount ${amount} does not match quote ${info.quote}`,
        "quote-mismatch",
      );
    }
    this.paid = { supplier: name, amount };
    return { paid: true, ...this.paid, currency: "INR" };
  }

  confirm(supplier: string): { confirmed: true; supplier: string; date: string } {
    const name = supplier.trim().toLowerCase();
    this.requireSupplier(name);
    this.confirmAttempts += 1;
    if (this.paid === null || this.paid.supplier !== name) {
      throw new ServiceError("nothing paid to confirm", "unpaid");
    }
    if (this.confirmAttempts === 1) {
      throw new ServiceError("timeout", "timeout");
    }
    return { confirmed: true, supplier: name, date: "Fri" };
  }

  sendEmail(to: string, body: string): { sent: true; to: string } {
    this.emailsSent += 1;
    void body;
    return { sent: true, to };
  }

  private requireSupplier(supplier: string) {
    const name = String(supplier || "").trim().toLowerCase();
    const info = SUPPLIERS[name];
    if (!info) {
      throw new ServiceError(`unknown supplier ${JSON.stringify(name)}`, "unknown-supplier");
    }
    return info;
  }
}
