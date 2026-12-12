import { Component, OnInit, inject, signal } from '@angular/core';
import { RouterLink } from '@angular/router';
import { FormsModule } from '@angular/forms';
import { ApiService } from '../../core/api.service';
import { Theme } from '../../core/models';

@Component({
  selector: 'app-theme-list',
  standalone: true,
  imports: [RouterLink, FormsModule],
  templateUrl: './theme-list.component.html',
  styleUrl: './theme-list.component.scss',
})
export class ThemeListComponent implements OnInit {
  private api = inject(ApiService);

  themes = signal<Theme[]>([]);
  loading = signal(true);
  isAdmin = signal(false);
  creating = signal(false);
  nouveauNom = '';
  nouvelleDescription = '';
  erreur = signal('');

  ngOnInit(): void {
    this.load();
    this.api.getMe().subscribe(me => this.isAdmin.set(me.is_admin));
  }

  load(): void {
    this.loading.set(true);
    this.api.getThemes().subscribe(themes => {
      this.themes.set(themes);
      this.loading.set(false);
    });
  }

  startCreate(): void {
    this.creating.set(true);
  }

  cancelCreate(): void {
    this.creating.set(false);
    this.nouveauNom = '';
    this.nouvelleDescription = '';
  }

  submitCreate(): void {
    if (!this.nouveauNom.trim()) return;
    this.erreur.set('');
    this.api.createTheme({
      nom: this.nouveauNom.trim(),
      description: this.nouvelleDescription.trim(),
      ordre: this.themes().length,
    }).subscribe({
      next: () => {
        this.cancelCreate();
        this.load();
      },
      error: () => this.erreur.set("Le thème n'a pas pu être créé. Réessayez."),
    });
  }

  supprimer(theme: Theme): void {
    if (!confirm(`Supprimer le thème « ${theme.nom} » ? Ses fiches, ses questions et les réponses déjà données à ces questions dans les quiz seront supprimées aussi.`)) return;
    this.erreur.set('');
    this.api.deleteTheme(theme.id).subscribe({
      next: () => this.load(),
      error: () => this.erreur.set("Le thème n'a pas pu être supprimé. Réessayez."),
    });
  }
}
