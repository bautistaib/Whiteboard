export const permissionOptions = [
  { key: "navigate", title: "Reunir a la mesa", detail: "Llevar a todos a la escena que estás viendo y usarla para las nuevas conexiones." },
  { key: "scenes", title: "Administrar escenas", detail: "Crear, renombrar y borrar escenas de la campaña." },
  { key: "maps", title: "Editar mapas y grilla", detail: "Subir fondos, calibrar la grilla y colocar marcadores." },
  { key: "objects", title: "Editar objetos ajenos", detail: "Mover, modificar y borrar tokens y dibujos de otras personas." },
  { key: "library", title: "Administrar la biblioteca", detail: "Borrar recursos de cualquier participante." },
  { key: "camera", title: "Guiar la cámara", detail: "Compartir la vista con quienes activaron el seguimiento." },
  { key: "invite", title: "Compartir el enlace", detail: "Ver y copiar el enlace público del túnel para invitar jugadores." },
  { key: "deleteCampaign", title: "Borrar esta campaña", detail: "Eliminar definitivamente sus escenas, objetos y archivos." },
] as const;

export type Permission = typeof permissionOptions[number]["key"];

export interface PermissionMember {
  id: string;
  name: string;
  online: boolean;
  permissions: Permission[];
}
