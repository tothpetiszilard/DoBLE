// ==========================================
// FRDM-KW36 3D Nyomtatható Ház (Felül nyitott kábelkivezetéssel)
// ==========================================

// --- Megjelenítési beállítások ---
render_part = "both"; // "box", "lid", "both"

// --- Nyák és ház alapméretei (mm) ---
pcb_x = 53.5; // Panel szélessége (X irány, 2.5 és 50 mm-es furatokhoz)
pcb_y = 118.0; // Panel hossza (Y irány, a 92 mm-es furatokhoz igazítva)
wall = 2.0; // Falvastagság
tolerance = 0.3; // Illesztési hézag a fedélhez
corner_radius = 4.0; // Külső sarkok lekerekítési sugara (mm)

// --- Magasságok (mm) ---
standoff_h = 4.5; // Tartóoszlopok magassága
pcb_thick = 1.6; // Nyák vastagsága
top_clear = 12.0; // Hely a nyák felett

// --- Csavaroszlopok beállításai ---
pillar_dia = 5.5; // Oszlop külső átmérője (2.5 mm-es széltávolsághoz igazítva)
screw_hole = 2.5; // Csavarfurat átmérője (M3 önmetszőként vagy M2.5 csavarhoz)

// Számított belső méretek
inner_x = pcb_x + 2.0; 
inner_y = pcb_y + 2.0;
inner_z = standoff_h + pcb_thick + top_clear;

// Belső lekerekítés sugara (a falvastagsággal csökkentve)
inner_radius = max(0.5, corner_radius - wall);

// Nyák bal alsó sarkának eltolása a doboz belső falától
pcb_offset_x = wall + 1.0;
pcb_offset_y = wall + 1.0;

// ==========================================
// Fő modulok hívása
// ==========================================
if (render_part == "box") {
    bottom_box();
} else if (render_part == "lid") {
    top_lid();
} else {
    bottom_box();
    translate([inner_x + 15, 0, 0]) top_lid();
}

// ==========================================
// Segédmodul: Lekerekített sarkú hasáb
// ==========================================
module rounded_cube(size, r) {
    if (r <= 0.1) {
        cube(size);
    } else {
        safe_r = min(r, size[0]/2 - 0.01, size[1]/2 - 0.01);
        hull() {
            translate([safe_r, safe_r, 0]) cylinder(h = size[2], r = safe_r, $fn = 32);
            translate([size[0] - safe_r, safe_r, 0]) cylinder(h = size[2], r = safe_r, $fn = 32);
            translate([safe_r, size[1] - safe_r, 0]) cylinder(h = size[2], r = safe_r, $fn = 32);
            translate([size[0] - safe_r, size[1] - safe_r, 0]) cylinder(h = size[2], r = safe_r, $fn = 32);
        }
    }
}

// ==========================================
// Alsó doboz modul
// ==========================================
module bottom_box() {
    difference() {
        // Külső doboztest lekerekítve
        rounded_cube([inner_x + 2*wall, inner_y + 2*wall, inner_z + wall], corner_radius);
        
        // Belső üreg kivágása lekerekítve
        translate([wall, wall, wall])
            rounded_cube([inner_x, inner_y, inner_z + 1], inner_radius);
        
        // --- 1. Micro-USB kivágás (Alsó rövidebb falon, Y = 0 oldalon) ---
        usb_width = 11.0;
        usb_height = 6.5;
        usb_x_pos = 7; // Középre igazítva (szükség esetén módosítható)
        
        translate([wall + usb_x_pos, -1, wall + standoff_h + pcb_thick - 1])
            cube([usb_width, wall + 2, usb_height]);
        
        // --- 2. Felül nyitott (U-alakú) 6 mm-es kivágás táp és CAN vezetékeknek ---
        hole_dia = 6.0;
        hole_x_pos = inner_x / 2; // Középre igazítva
        hole_z_pos = wall + standoff_h + pcb_thick + 8.0;
        
        // Alsó félkörív
        translate([wall + hole_x_pos, inner_y + wall - 1, hole_z_pos])
            rotate([-90, 0, 0])
            cylinder(h = wall + 2, d = hole_dia, $fn=32);
            
        // Felfelé nyitott rész kivágása a doboz tetejéig
        translate([wall + hole_x_pos - hole_dia/2, inner_y + wall - 1, hole_z_pos])
            cube([hole_dia, wall + 2, inner_z + wall - hole_z_pos + 1]);
    }
    
    // --- Lemért rögzítőoszlopok [X, Y] ---
    mounting_holes = [
        [2.5, 36.0],
        [2.5, 92.0],
        [50.0, 37.0],
        [50.0, 92.0]
    ];
    
    for (pos = mounting_holes) {
        translate([pcb_offset_x + pos[0], pcb_offset_y + pos[1], wall]) {
            difference() {
                cylinder(h = standoff_h, d = pillar_dia, $fn=24);
                translate([0, 0, -0.5])
                    cylinder(h = standoff_h + 1, d = screw_hole, $fn=24);
            }
        }
    }
}

// ==========================================
// Fedél modul (lekerekített belső peremmel)
// ==========================================
module top_lid() {
    lip_h = 3.0;
    lip_w = 1.5;
    
    // Fedél alaplapja
    rounded_cube([inner_x + 2*wall, inner_y + 2*wall, wall], corner_radius);
    
    // Belső illesztő perem
    lip_outer_r = max(0.5, inner_radius - tolerance);
    lip_inner_r = max(0.5, lip_outer_r - lip_w);
    
    translate([wall + tolerance, wall + tolerance, wall])
    difference() {
        rounded_cube([inner_x - 2*tolerance, inner_y - 2*tolerance, lip_h], lip_outer_r);
        translate([lip_w, lip_w, -1])
            rounded_cube([inner_x - 2*tolerance - 2*lip_w, inner_y - 2*tolerance - 2*lip_w, lip_h + 2], lip_inner_r);
    }
}
