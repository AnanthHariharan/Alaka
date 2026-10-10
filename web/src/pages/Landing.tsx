import { useEffect } from "react";
import { Link } from "react-router-dom";
import { HOME_IN_APP, useAuth } from "../auth";
import shotDark from "../assets/overview-dark.webp";
import shotLight from "../assets/overview-light.webp";

/** What alakā is allowed to do, and what it is never able to do. Kept short and literally true. */
const CAN = [
  ["Read balances and transactions", "Through Plaid, with read-only access you grant bank by bank"],
  ["Sort and total your spending", "Categories, budgets and recurring bills, updated each morning"],
  ["Flag what looks odd", "Anything unclear lands in your Inbox for a quick decision"],
];
const CANNOT = [
  ["Move, send or spend money", "The bank connection has no permission to"],
  ["Show your data to anyone else", "Each person's ledger is walled off, family included"],
  ["Be joined by strangers", "Accounts exist by personal invitation only"],
];
const STEPS = [
  ["Connect your banks", "Sign in, then link each bank and card through Plaid, the service most banks use for this."],
  ["alakā keeps the books", "Every morning it fetches new transactions and sorts them into categories."],
  ["See where you stand", "Net worth, spending and budgets on one page. Anything uncertain waits in your Inbox."],
];

/** The front door for signed-out visitors: what alakā is, what it can't do, and the way in. Makes no data requests. */
export default function Landing() {
  const auth = useAuth();
  // One way in: signed out it leads to sign-in, signed in it opens the app.
  const enter = auth.status === "signedIn" ? { to: HOME_IN_APP, label: "Open alakā" } : { to: "/sign-in", label: "Sign in" };
  useEffect(() => {
    const before = document.title;
    document.title = "alakā";
    return () => { document.title = before; };
  }, []);

  return (
    <div className="landing">
      <header className="lp-nav">
        <Link to="/" className="lp-brand" aria-label="alakā, home"><span className="emblem" aria-hidden="true" />alakā</Link>
        <nav aria-label="Page">
          <a href="#how" className="lp-link">How it works</a>
          <a href="#privacy" className="lp-link">Privacy</a>
          <Link to={enter.to} className="btn">{enter.label}</Link>
        </nav>
      </header>

      <main>
        <section className="folio" aria-labelledby="lp-title">
          <div className="folio-text">
            <h1 id="lp-title">All your accounts, balanced in one quiet ledger</h1>
            <p>alakā reads your banks and cards each morning, sorts every transaction, and shows where you stand.</p>
            <div className="folio-ctas">
              <Link to={enter.to} className="btn lp-cta">{enter.label}</Link>
              <a href="#privacy" className="lp-quiet">See what it can't do</a>
            </div>
          </div>
          <div className="folio-plate-side">
            <span className="emblem foil folio-mark" aria-hidden="true" />
            <figure className="plate">
              <picture>
                <source srcSet={shotDark} media="(prefers-color-scheme: dark)" />
                <img src={shotLight} width={1600} height={1000} alt="The alakā Overview page, showing net worth, this month's spending and budgets for an example household." />
              </picture>
            </figure>
          </div>
        </section>

        <section id="how" className="lp-how" aria-labelledby="lp-how-title">
          <h2 id="lp-how-title">How it works</h2>
          <ol>
            {STEPS.map(([title, text]) => (
              <li key={title}><h3>{title}</h3><p>{text}</p></li>
            ))}
          </ol>
        </section>

        <section id="privacy" className="lp-ledger" aria-labelledby="lp-privacy-title">
          <h2 id="lp-privacy-title">What alakā can and can't do</h2>
          <div className="lp-table">
            <div className="lp-col">
              <h3>It can</h3>
              {CAN.map(([lead, note]) => <p key={lead}>{lead}<small>{note}</small></p>)}
            </div>
            <div className="lp-col">
              <h3>It cannot</h3>
              {CANNOT.map(([lead, note]) => <p key={lead}>{lead}<small>{note}</small></p>)}
            </div>
          </div>
        </section>
      </main>

      <footer className="lp-foot">
        <span className="emblem" aria-hidden="true" />
        <p>alakā is private and open by invitation only.</p>
        <Link to={enter.to}>{enter.label}</Link>
      </footer>
    </div>
  );
}
