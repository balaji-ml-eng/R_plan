
import * as THREE from "three";
import type { GeneratedObject } from "./types";

export function buildGeneratedObject(
  object: GeneratedObject,
  ground: THREE.Vector3
): THREE.Group {
  const group = new THREE.Group();

  group.name = object.name;
  group.userData.objectId = object.id;
  group.userData.plotNo = object.plot_no;

  group.position.copy(ground);
  group.rotation.y = object.angle;

  for (const part of object.parts) {
    const [width, depth, height] = part.size;
    const [x, y, z] = part.offset;

    let geometry: THREE.BufferGeometry;

    switch (part.shape) {
      case "cylinder":
        geometry = new THREE.CylinderGeometry(
          0.5, 0.5, 1, 32
        );
        break;

      case "sphere":
        geometry = new THREE.SphereGeometry(
          0.5, 32, 16
        );
        break;

      case "cone":
        geometry = new THREE.ConeGeometry(
          0.5, 1, 32
        );
        break;

      case "extrusion": {
        const points = part.profile ?? [];

        if (points.length < 3) {
          throw new Error("Invalid extrusion profile");
        }

        const shape = new THREE.Shape();

        points.forEach(([px, py], index) => {
          if (index === 0) shape.moveTo(px, py);
          else shape.lineTo(px, py);
        });

        shape.closePath();

        geometry = new THREE.ExtrudeGeometry(shape, {
          depth: 1,
          steps: 1,
          bevelEnabled: false
        });

        geometry.rotateX(-Math.PI / 2);
        geometry.translate(0, -0.5, 0);

        break;
      }

      case "triangular_prism": {
        const shape = new THREE.Shape();

        shape.moveTo(-0.5, -0.5);
        shape.lineTo(0.5, -0.5);
        shape.lineTo(0, 0.5);
        shape.closePath();

        geometry = new THREE.ExtrudeGeometry(shape, {
          depth: 1,
          steps: 1,
          bevelEnabled: false
        });

        geometry.translate(0, 0, -0.5);

        break;
      }

      default:
        geometry = new THREE.BoxGeometry(1, 1, 1);
    }

    const appearances = {
      matte: { roughness: 0.7, metalness: 0.05 },
      glass: { roughness: 0.08, metalness: 0.1 },
      metal: { roughness: 0.25, metalness: 0.85 },
      concrete: { roughness: 0.95, metalness: 0 },
      wood: { roughness: 0.8, metalness: 0 },
      water: { roughness: 0.12, metalness: 0.1 }
    };

    const finish = part.material ?? "matte";
    const transparent = finish === "glass" || finish === "water";

    const material = new THREE.MeshStandardMaterial({
      color: part.color,
      ...appearances[finish],
      transparent,
      opacity: finish === "glass" ? 0.45
        : finish === "water" ? 0.8 : 1,
      depthWrite: !transparent
    });

    const mesh = new THREE.Mesh(geometry, material);

    mesh.scale.set(width, height, depth);
    mesh.position.set(x, z + height / 2, -y);

    mesh.rotation.y = THREE.MathUtils.degToRad(
      part.rotation_deg ?? 0
    );

    mesh.castShadow = true;
    mesh.receiveShadow = true;

    group.add(mesh);
  }

  return group;
}
