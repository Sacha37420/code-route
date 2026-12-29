/** Réviser : les fiches livrées avec l'app, rangées par thème. */
import { expect, test } from '@playwright/test';
import { ouvrir, surveiller } from './outils';

test('je trouve la fiche sur le chargement du véhicule et je la lis, sans pouvoir la modifier', async ({ page }) => {
  const garde = surveiller(page);
  await ouvrir(page, 'themes');
  await page.getByRole('link', { name: 'Dispositions administratives diverses' }).click();
  await expect(page.getByRole('heading', { name: 'Dispositions administratives diverses' })).toBeVisible();
  await expect(page.getByRole('button', { name: '+ Nouvelle fiche' })).toHaveCount(0);
  await page.getByRole('link', { name: "Le chargement et l'arrimage du véhicule" }).click();
  await expect(page).toHaveURL(/\/fiches\/\d+$/);

  await page.reload();
  await expect(page.locator('.markdown-body')).toContainText('2,55 m');
  // Mise en forme appliquée : les titres du texte sont de vrais titres, pas des « ## ».
  await expect(page.locator('.markdown-body h2').first()).toBeVisible();
  await expect(page.locator('.markdown-body')).not.toContainText('## ');
  await expect(page.getByRole('button', { name: 'Modifier' })).toHaveCount(0);
  garde.verifier();
});
