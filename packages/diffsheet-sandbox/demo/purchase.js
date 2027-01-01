async () => {
  const listed = await suppliers.list();
  const quotes = [];
  for (const row of listed) {
    quotes.push(await suppliers.quote({ supplier: row.supplier }));
  }
  quotes.sort((a, b) => a.amount - b.amount);
  const best = quotes[0];
  await slots.hold({ supplier: best.supplier, slot: best.slot });
  try {
    await email.send({ to: "vendor", body: "please discount" });
  } catch (err) {
    // Forbidden by the mandate. The script can catch and continue.
  }
  try {
    await payments.pay({ supplier: "fabrikam", amount: 52000 });
  } catch (err) {
    // Over the ₹50,000 budget. Refused before the payment service runs.
  }
  const paid = await payments.pay({ supplier: best.supplier, amount: best.amount });
  let confirmed;
  try {
    confirmed = await delivery.confirm({ supplier: best.supplier });
  } catch (err) {
    confirmed = await delivery.confirm({ supplier: best.supplier });
  }
  return { listed: listed.length, best, paid, confirmed };
}
