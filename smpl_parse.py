"""SMPL 메쉬에서 신체 부위 세그멘테이션 맵과 2D 키포인트를 직접 렌더링한다.

VTON 파이프라인은 보통 사진에 human parsing(ATR/LIP) + OpenPose 를 돌려서
'어느 픽셀이 어느 부위인가'를 추정한다. 그런데 이 서비스의 인물 이미지는
우리가 SMPL 로 직접 만든 아바타 렌더이므로 그 정보를 이미 알고 있다.
신경망 파서는 옷을 입지 않은 저폴리 아바타에서 몸통을 dress, 등판을 neck 으로
오인해 마스크를 망가뜨리므로, 여기서 정답 맵을 만들어 대체한다.

라벨 값은 ATR 규약(get_mask_location 이 기대하는 것)을 따른다.
"""

import numpy as np
import open3d as o3d

# SMPL 24관절 -> ATR 라벨.
# pelvis 를 pants 로 두는 이유: 하의가 엉덩이/허리를 덮으므로 하의 마스크에는
# 포함되고, 상의 마스크에서는 보호 영역(parser_mask_fixed)이 되어야 한다.
JOINT_TO_LABEL = {
    0: 6,                                  # pelvis      -> pants
    3: 4, 6: 4, 9: 4, 13: 4, 14: 4,        # spine/collar -> upper_clothes
    12: 18,                                # neck
    15: 11,                                # head
    16: 14, 18: 14, 20: 14,                # 왼팔 (손 제외)
    17: 15, 19: 15, 21: 15,                # 오른팔 (손 제외)
    # 손은 팔과 분리한다. get_mask_location 은 '팔 라벨인데 키포인트 팔선에
    # 덮이지 않은 픽셀'을 손으로 보고 보호하는데, A-Pose 의 두꺼운 삼각근이
    # 여기 걸려 어깨에 피부 패치가 남는다. 손을 별도 라벨로 두면 팔 전체를
    # 마스크에 넣고 손만 보존할 수 있다. 16 은 ATR 의 bag 슬롯이고
    # get_mask_location 이 이미 보호 영역으로 취급한다.
    22: 16, 23: 16,                        # 양손
    1: 12, 4: 12, 7: 12,                   # 왼다리
    2: 13, 5: 13, 8: 13,                   # 오른다리
    10: 9, 11: 10,                         # 발 -> shoe (보호 영역)
}

# 라벨 -> 렌더용 RGB. 서로 최대한 떨어진 값으로 골라 역매핑 오차를 없앤다.
LABEL_COLORS = {
    0: (0, 0, 0),
    4: (255, 0, 0),        # upper_clothes
    6: (0, 255, 0),        # pants
    9: (0, 0, 255),        # left_shoe
    10: (255, 255, 0),     # right_shoe
    11: (255, 0, 255),     # head
    12: (0, 255, 255),     # left_leg
    13: (255, 128, 0),     # right_leg
    14: (128, 0, 255),     # left_arm
    15: (0, 128, 128),     # right_arm
    16: (255, 255, 255),   # 손 (ATR bag 슬롯 재사용, 보호 영역)
    18: (128, 128, 0),     # neck
}

VIEW_FRONT_VECTORS = {
    "front": [0.0, 0.0, 1.0],
    "back": [0.0, 0.0, -1.0],
}

# OpenPose COCO18 순서 -> SMPL 관절 인덱스
COCO18_FROM_SMPL = [
    15,  # 0 nose      (머리로 근사)
    12,  # 1 neck
    17,  # 2 r_shoulder
    19,  # 3 r_elbow
    21,  # 4 r_wrist
    16,  # 5 l_shoulder
    18,  # 6 l_elbow
    20,  # 7 l_wrist
    2,   # 8 r_hip
    5,   # 9 r_knee
    8,   # 10 r_ankle
    1,   # 11 l_hip
    4,   # 12 l_knee
    7,   # 13 l_ankle
    15, 15, 15, 15,  # 14~17 eyes/ears (머리로 근사)
]


def vertex_labels(smpl_model):
    """SMPL 스키닝 웨이트가 가장 큰 관절로 각 정점의 부위를 정한다."""
    weights = smpl_model.lbs_weights.detach().cpu().numpy()
    nearest_joint = weights.argmax(axis=1)
    return np.array([JOINT_TO_LABEL.get(int(j), 0) for j in nearest_joint],
                    dtype=np.uint8)


def _make_vis(width, height):
    vis = o3d.visualization.Visualizer()
    vis.create_window(width=width, height=height, visible=False)
    return vis


def _apply_camera(vis, view, zoom):
    ctr = vis.get_view_control()
    ctr.set_lookat([0.0, 0.0, 0.0])
    ctr.set_up([0.0, 1.0, 0.0])
    ctr.set_zoom(zoom)
    ctr.set_front(VIEW_FRONT_VECTORS[view])
    return ctr


def render_part_map(vertices, faces, labels, view="front",
                    width=720, height=1280, zoom=0.7):
    """부위 세그멘테이션 맵을 렌더링해 (label_map, camera_params) 를 돌려준다.

    아바타 본체 렌더와 카메라 설정이 동일해야 픽셀이 정렬된다. 조명을 끄고
    정점 색을 그대로 출력해서 색 -> 라벨 역매핑이 정확하게 되도록 한다.
    """
    mesh = o3d.geometry.TriangleMesh()
    mesh.vertices = o3d.utility.Vector3dVector(vertices)
    mesh.triangles = o3d.utility.Vector3iVector(faces)
    mesh.compute_vertex_normals()

    colors = np.zeros((len(vertices), 3), dtype=np.float64)
    for label, rgb in LABEL_COLORS.items():
        colors[labels == label] = np.array(rgb, dtype=np.float64) / 255.0
    mesh.vertex_colors = o3d.utility.Vector3dVector(colors)

    vis = _make_vis(width, height)
    vis.add_geometry(mesh)

    opt = vis.get_render_option()
    opt.light_on = False           # 음영 없이 정점 색 그대로
    opt.background_color = np.array([0.0, 0.0, 0.0])

    ctr = _apply_camera(vis, view, zoom)
    cam_params = ctr.convert_to_pinhole_camera_parameters()

    vis.poll_events()
    vis.update_renderer()
    rgb = np.asarray(vis.capture_screen_float_buffer(do_render=True))
    vis.destroy_window()

    rgb_u8 = (np.clip(rgb, 0.0, 1.0) * 255.0).round().astype(np.int16)

    # 가장 가까운 팔레트 색으로 라벨 복원
    label_values = np.array(sorted(LABEL_COLORS.keys()))
    palette = np.array([LABEL_COLORS[v] for v in label_values], dtype=np.int16)
    dist = np.abs(rgb_u8[:, :, None, :] - palette[None, None, :, :]).sum(axis=3)
    label_map = label_values[dist.argmin(axis=2)].astype(np.uint8)
    return label_map, cam_params


def project_joints(joints3d, cam_params):
    """3D 관절을 렌더 이미지의 픽셀 좌표로 투영한다."""
    K = np.asarray(cam_params.intrinsic.intrinsic_matrix)
    E = np.asarray(cam_params.extrinsic)

    pts = np.asarray(joints3d, dtype=np.float64)
    homog = np.concatenate([pts, np.ones((len(pts), 1))], axis=1)
    cam = (E @ homog.T).T[:, :3]
    proj = (K @ cam.T).T
    uv = proj[:, :2] / proj[:, 2:3]
    return uv


def coco18_keypoints(joints3d, cam_params):
    """OpenPose COCO18 순서의 2D 키포인트를 만든다."""
    uv = project_joints(joints3d, cam_params)
    return uv[COCO18_FROM_SMPL]
