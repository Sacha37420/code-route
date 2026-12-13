import { Component, OnInit, inject, signal } from '@angular/core';
import { ActivatedRoute, Router, RouterLink } from '@angular/router';
import { FormsModule } from '@angular/forms';
import { marked } from 'marked';
import { ApiService } from '../../core/api.service';
import { ProtectedImageComponent } from '../../core/protected-image.component';
import { FicheCours, IllustrationDisponible } from '../../core/models';

@Component({
  selector: 'app-fiche-detail',
  standalone: true,
  imports: [RouterLink, FormsModule, ProtectedImageComponent],
  templateUrl: './fiche-detail.component.html',
  styleUrl: './fiche-detail.component.scss',
})
export class FicheDetailComponent implements OnInit {
  private api = inject(ApiService);
  private route = inject(ActivatedRoute);
  private router = inject(Router);

  fiche = signal<FicheCours | undefined>(undefined);
  contenuHtml = signal('');
  loading = signal(true);
  isAdmin = signal(false);
  editing = signal(false);
  banque = signal<IllustrationDisponible[]>([]);
  showBanque = signal(false);
  erreur = signal('');

  // Champs d'édition
  editTitre = '';
  editContenu = '';
  editOrdre = 0;
  editCredit = '';
  fichierChoisi: File | null = null;

  ngOnInit(): void {
    const id = Number(this.route.snapshot.paramMap.get('id'));
    this.api.getMe().subscribe(me => this.isAdmin.set(me.is_admin));
    this.api.getFiche(id).subscribe(fiche => {
      this.fiche.set(fiche);
      this.renderMarkdown(fiche.contenu);
      this.editTitre = fiche.titre;
      this.editContenu = fiche.contenu;
      this.editOrdre = fiche.ordre;
      this.editCredit = fiche.illustration_credit;
      this.loading.set(false);
    });
  }

  private renderMarkdown(md: string): void {
    // `marked` laisse passer le HTML brut du Markdown : c'est l'assainisseur
    // d'Angular (liaison `[innerHTML]` d'une chaîne) qui retire scripts,
    // attributs `on…` et liens `javascript:`. Ne jamais le court-circuiter.
    this.contenuHtml.set(marked.parse(md || '', { async: false }) as string);
  }

  illustrationUrl(): string {
    return this.api.ficheIllustrationUrl(this.fiche()!.id);
  }

  startEdit(): void {
    this.editing.set(true);
  }

  cancelEdit(): void {
    this.editing.set(false);
    this.fichierChoisi = null;
    this.showBanque.set(false);
  }

  onFichierChange(event: Event): void {
    const input = event.target as HTMLInputElement;
    this.fichierChoisi = input.files?.[0] ?? null;
  }

  toggleBanque(): void {
    this.showBanque.update(v => !v);
    if (this.showBanque() && this.banque().length === 0) {
      this.api.getIllustrationsDisponibles().subscribe(items => this.banque.set(items));
    }
  }

  choisirDansBanque(item: IllustrationDisponible): void {
    const fiche = this.fiche()!;
    const fd = new FormData();
    fd.set('theme', String(fiche.theme));
    fd.set('titre', this.editTitre);
    fd.set('contenu', this.editContenu);
    fd.set('ordre', String(this.editOrdre));
    fd.set('illustration_path', item.relative_path);
    fd.set('illustration_credit', item.credit);
    this.erreur.set('');
    this.api.updateFiche(fiche.id, fd).subscribe({
      next: updated => {
        this.fiche.set(updated);
        this.editCredit = updated.illustration_credit;
        this.showBanque.set(false);
      },
      error: () => this.erreur.set("L'illustration n'a pas pu être choisie. Réessayez."),
    });
  }

  submitEdit(): void {
    const fiche = this.fiche()!;
    const fd = new FormData();
    fd.set('theme', String(fiche.theme));
    fd.set('titre', this.editTitre);
    fd.set('contenu', this.editContenu);
    fd.set('ordre', String(this.editOrdre));
    fd.set('illustration_credit', this.editCredit);
    if (this.fichierChoisi) fd.set('illustration_file', this.fichierChoisi);
    this.erreur.set('');
    this.api.updateFiche(fiche.id, fd).subscribe({
      next: updated => {
        this.fiche.set(updated);
        this.renderMarkdown(updated.contenu);
        this.cancelEdit();
      },
      error: () => this.erreur.set("La fiche n'a pas pu être enregistrée. Réessayez."),
    });
  }

  supprimer(): void {
    const fiche = this.fiche()!;
    if (!confirm(`Supprimer la fiche « ${fiche.titre} » ?`)) return;
    this.erreur.set('');
    this.api.deleteFiche(fiche.id).subscribe({
      next: () => this.router.navigate(['/themes', fiche.theme]),
      error: () => this.erreur.set("La fiche n'a pas pu être supprimée. Réessayez."),
    });
  }
}
