# El repositorio como código

`main.tf` describe el repositorio del CRM: visibilidad, cómo se integra, la protección de `main` y el secreto que usa Claude en Actions. Cambiar una regla es cambiar este archivo, con su PR, en vez de pulsar botones que nadie recuerda.

```bash
export GITHUB_TOKEN=$(gh auth token)
tofu init
tofu plan -out cambios.tfplan     # solo mira
tofu apply cambios.tfplan         # aplica exactamente lo que se ha revisado
```

- **La regla no tiene excepciones.** El dueño también necesita una PR y los tres trabajos en verde.
- **Cero aprobaciones.** El repositorio lo lleva una persona, y GitHub no deja aprobar una PR propia. En un equipo sería 1.
- **`prevent_destroy`.** Ningún `apply` puede borrar el repositorio.
- **El estado no se versiona.** Se queda en el equipo que aplica. El secreto entra ya cifrado con la clave pública del repositorio, así que tampoco el estado lo contiene en claro.
