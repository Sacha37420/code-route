/**
 * S'entraîner au code de la route avec les questions livrées avec l'app (migrations). Les questions
 * arrivent dans un ordre tiré au sort : la bonne réponse se cherche d'après l'énoncé affiché.
 */
import { expect, test, type Page } from '@playwright/test';
import { ouvrirAvecApi } from './aides';
import { ouvrir, surveiller } from './outils';

interface Connue { enonce: RegExp; juste: string; fausse: string }

const ADMINISTRATIF: Connue[] = [
  { enonce: /permis probatoire/, juste: '6 points', fausse: '12 points' },
  { enonce: /contrôle technique/, juste: 'Tous les 2 ans, à partir de 4 ans', fausse: 'Jamais pour un véhicule de particulier' },
];
const LA_ROUTE: Connue[] = [
  { enonce: /limitation à 50 km\/h/, juste: "Dès le panneau d'entrée d'agglomération", fausse: '' },
  { enonce: /panneau de danger/, juste: 'Vrai', fausse: 'Faux' },
];
const SECOURS: Connue[] = [
  { enonce: /ordre correct/, juste: 'Protéger, alerter, secourir', fausse: '' },
  { enonce: /douleurs au dos/, juste: 'La maintenir immobile et la rassurer en attendant les secours', fausse: "Lui faire boire de l'eau pour la réconforter" },
  { enonce: /casque/, juste: 'Faux', fausse: 'Vrai' },
];

async function demarrer(page: Page, theme: string, difficulte: string): Promise<string> {
  await ouvrir(page, 'quiz');
  await page.getByRole('checkbox', { name: theme, exact: true }).check();
  await page.getByLabel('Difficulté').selectOption(difficulte);
  await page.getByRole('button', { name: 'Démarrer le quiz' }).click();
  await expect(page).toHaveURL(/\/quiz\/\d+$/);
  return page.url().match(/\/quiz\/(\d+)$/)![1];
}

/** Attend la question numéro `n` et rend sa fiche. */
async function question(page: Page, n: number, total: number, connues: Connue[]): Promise<Connue> {
  await expect(page.getByText(`Question ${n} / ${total} —`)).toBeVisible();
  const enonce = await page.locator('.question-card h2').innerText();
  const connue = connues.find((c) => c.enonce.test(enonce));
  expect(connue, `question inattendue : ${enonce}`).toBeDefined();
  return connue!;
}

async function repondre(page: Page, texte: string, verdict: '✔ Bonne réponse' | '✘ Réponse incorrecte'): Promise<void> {
  await expect(page.getByRole('button', { name: 'Valider' })).toBeDisabled();
  await page.getByRole('radio', { name: texte, exact: true }).check();
  await page.getByRole('button', { name: 'Valider' }).click();
  await expect(page.locator('.verdict')).toHaveText(verdict);
}

const suivante = (page: Page) => page.getByRole('button', { name: 'Question suivante' }).click();

async function terminer(page: Page, score: string): Promise<void> {
  await page.getByRole('button', { name: 'Terminer le quiz' }).click();
  await expect(page.getByRole('heading', { name: 'Quiz terminé' })).toBeVisible();
  await expect(page.locator('.score')).toHaveText(score);
}

test('je passe un quiz, je vois mes erreurs corrigées, et mon score reste dans mon historique', async ({ page }) => {
  const garde = surveiller(page);
  const id = await demarrer(page, 'Dispositions administratives diverses', 'facile');

  await repondre(page, (await question(page, 1, 2, ADMINISTRATIF)).juste, '✔ Bonne réponse');
  await suivante(page);
  const ratee = await question(page, 2, 2, ADMINISTRATIF);
  await repondre(page, ratee.fausse, '✘ Réponse incorrecte');
  await expect(page.locator('.correction-reponses li.correcte')).toContainText(ratee.juste);
  await terminer(page, '1 / 2');

  await page.getByRole('button', { name: 'Voir la correction détaillée' }).click();
  await expect(page).toHaveURL(new RegExp(`/historique/${id}$`));
  await page.reload();
  await expect(page.getByText('Score : 1 / 2', { exact: true })).toBeVisible();
  const erreur = page.locator('.question-review').filter({ hasText: ratee.enonce });
  await expect(erreur.locator('.verdict')).toHaveText('✘ Incorrect');
  await expect(erreur.locator('li.choisie')).toContainText(`${ratee.fausse}`);
  await expect(erreur.locator('li.choisie')).toContainText('(votre réponse)');
  await expect(erreur.locator('li.correcte')).toContainText(ratee.juste);

  await ouvrir(page, 'historique');
  await expect(page.locator(`a[href$="/historique/${id}"]`)).toContainText('1 / 2 (50%)');
  garde.verifier();
});

test("les bonnes réponses restent cachées jusqu'à ma réponse, et je ne peux répondre qu'une fois", async ({ page }) => {
  // La banque de questions est interdite aux élèves : ce refus (403) est ce que le test vérifie.
  const garde = surveiller(page, [/\/api\/questions\/$/]);
  const api = await ouvrirAvecApi(page, 'quiz');
  const [depart] = await Promise.all([
    page.waitForResponse((r) => r.url().endsWith('/api/quiz/demarrer/')),
    demarrer(page, 'La circulation routière', 'difficile'),
  ]);
  const { session, questions } = await depart.json();
  const secrets = /"correcte"|"explication/;
  expect(questions).toHaveLength(1);
  expect(JSON.stringify(questions)).not.toMatch(secrets);
  const pendant = await api('GET', `/api/quiz/${session.id}/`);
  expect(JSON.stringify(pendant.corps.reponses_donnees[0].question)).not.toMatch(secrets);
  expect((await api('GET', '/api/questions/')).status).toBe(403);
  await expect(page.getByRole('link', { name: 'Banque de questions' })).toHaveCount(0);

  // Deux réponses sont attendues : n'en donner qu'une ne suffit pas.
  await page.getByRole('checkbox', { name: "Un piéton s'engage sur le passage piéton devant vous" }).check();
  await page.getByRole('button', { name: 'Valider' }).click();
  await expect(page.locator('.verdict')).toHaveText('✘ Réponse incorrecte');
  await expect(page.locator('.correction-reponses li.correcte')).toHaveCount(2);

  // La correction lue, répondre juste après coup est refusé et ne change pas le score.
  const apres = await api('GET', `/api/quiz/${session.id}/`);
  const bonnes = apres.corps.reponses_donnees[0].question.reponses
    .filter((r: { correcte: boolean }) => r.correcte)
    .map((r: { id: number }) => r.id);
  expect(bonnes).toHaveLength(2);
  const triche = await api('POST', `/api/quiz/${session.id}/repondre/`, {
    question: questions[0].id, reponses_choisies: bonnes, temps_ms: 1,
  });
  expect(triche.status).toBe(409);
  await terminer(page, '0 / 1');
  garde.verifier();
});

test("si je recharge la page au milieu d'un quiz, je reprends où j'en étais", async ({ page }) => {
  const garde = surveiller(page);
  await demarrer(page, 'La route', 'facile');
  await repondre(page, (await question(page, 1, 2, LA_ROUTE)).juste, '✔ Bonne réponse');
  await suivante(page);
  await question(page, 2, 2, LA_ROUTE);

  await page.reload();
  const reprise = await question(page, 2, 2, LA_ROUTE);
  await repondre(page, reprise.juste, '✔ Bonne réponse');
  await terminer(page, '2 / 2');
  garde.verifier();
});

test('mon bilan compte mes quiz terminés par thème, pas celui que j\'ai abandonné', async ({ page }) => {
  const garde = surveiller(page);
  const theme = 'Les premiers secours';
  // Aucun autre test de ce dossier n'utilise ce thème : ses chiffres ne viennent que d'ici.
  const abandonne = await demarrer(page, theme, 'facile');
  await repondre(page, (await question(page, 1, 1, SECOURS)).juste, '✔ Bonne réponse');

  await demarrer(page, theme, '');
  let ratees = 0;
  for (const n of [1, 2, 3]) {
    const q = await question(page, n, 3, SECOURS);
    const rater = q.enonce.test('douleurs au dos');
    if (rater) ratees += 1;
    await repondre(page, rater ? q.fausse : q.juste, rater ? '✘ Réponse incorrecte' : '✔ Bonne réponse');
    if (n < 3) await suivante(page);
  }
  expect(ratees).toBe(1);
  await terminer(page, '2 / 3');

  // Le bilan est calculé en tâche de fond après le quiz : on recharge jusqu'à le voir.
  await expect(async () => {
    await ouvrir(page, 'bilan');
    const ligne = page.locator('.stats-list li').filter({ hasText: theme });
    await expect(ligne.locator('.taux')).toHaveText(/^\s*2\/3 \(67(\.\d+)?%\)\s*$/, { timeout: 3_000 });
  }).toPass({ timeout: 25_000 });

  await ouvrir(page, 'historique');
  await expect(page.locator(`a[href$="/historique/${abandonne}"]`)).toContainText('En cours');
  garde.verifier();
});
