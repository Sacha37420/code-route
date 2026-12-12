import { Component, inject, signal } from '@angular/core';
import { KeycloakService } from '../../core/keycloak.service';
import { AiStatusBannerComponent } from '../../shared/lab-ai/ai-status-banner.component';

/** Paramétrage (administrateurs). La clé Mistral a disparu avec le chantier
 *  « modal-ia » : l'IA passe par l'IA du lab, que chaque personne active pour
 *  elle-même dans oauth-hub (bandeau d'état en tête). Reste l'outil d'administration. */
@Component({
  selector: 'app-parametrage',
  standalone: true,
  imports: [AiStatusBannerComponent],
  templateUrl: './parametrage.component.html',
  styleUrl: './parametrage.component.scss',
})
export class ParametrageComponent {
  private kc = inject(KeycloakService);

  tokenCopie = signal(false);

  copierToken(): void {
    const token = this.kc.getToken();
    if (!token) return;
    navigator.clipboard.writeText(token).then(() => {
      this.tokenCopie.set(true);
      setTimeout(() => this.tokenCopie.set(false), 2000);
    });
  }
}
