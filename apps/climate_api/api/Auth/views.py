# apps/climate_api/api/auth/views.py
from django.contrib.auth import authenticate, get_user_model, login, logout
from rest_framework import status
from rest_framework.decorators import api_view, permission_classes
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.climate_api.api.auth.permissions import IsAdminOrStaff
from apps.climate_api.api.auth.serializers import UserManagementSerializer
from apps.climate_api.utils.helpers import paginate_queryset

User = get_user_model()

@api_view(['POST'])
def login_view(request):
    """Authenticate user and establish session/cookie."""
    username = request.data.get('username')
    password = request.data.get('password')

    if not username or not password:
        return Response(
            {'error': 'Please provide both username and password.'}, 
            status=status.HTTP_400_BAD_REQUEST
        )

    user = authenticate(request, username=username, password=password)
    
    if user is not None:
        if not user.is_active:
            return Response({'error': 'This user account is inactive.'}, status=status.HTTP_403_FORBIDDEN)
        
        login(request, user)
        return Response({
            'message': 'Logged in successfully',
            'user': {
                'id': user.id,
                'username': user.username,
                'email': user.email,
                'is_staff': user.is_staff,
                'is_superuser': user.is_superuser,
            }
        }, status=status.HTTP_200_OK)
    
    return Response({'error': 'Invalid credentials.'}, status=status.HTTP_401_UNAUTHORIZED)


@api_view(['POST'])
@permission_classes([IsAuthenticated])
def logout_view(request):
    """Terminate current user session."""
    logout(request)
    return Response({'message': 'Logged out successfully.'}, status=status.HTTP_200_OK)


@api_view(['GET'])
@permission_classes([IsAuthenticated])
def current_user_view(request):
    """Return profile details for the currently authenticated user."""
    user = request.user
    return Response({
        'id': user.id,
        'username': user.username,
        'email': user.email,
        'is_staff': user.is_staff,
        'is_superuser': user.is_superuser,
    }, status=status.HTTP_200_OK)
@api_view(['GET', 'POST'])
@permission_classes([IsAdminOrStaff])
def user_list_create_view(request):
    """
    GET: List all system users with built-in offset pagination.
    POST: Provision a new staff, admin, or standard user account.
    """
    if request.method == 'GET':
        queryset = User.objects.all().order_by('-date_joined')
        try:
            paginated_items, meta = paginate_queryset(queryset, request, page_size=25)
            serializer = UserManagementSerializer(paginated_items, many=True)
            return Response({
                'ok': True,
                'meta': meta,
                'results': serializer.data
            }, status=status.HTTP_200_OK)
        except Exception:
            # Fallback block if pagination query params are unparseable
            serializer = UserManagementSerializer(queryset[:100], many=True)
            return Response({'ok': True, 'results': serializer.data}, status=status.HTTP_200_OK)

    elif request.method == 'POST':
        # Security Guard: Prevent standard staff from bootstrapping superuser accounts
        is_superuser_requested = request.data.get('is_superuser', False)
        if is_superuser_requested and not request.user.is_superuser:
            return Response(
                {'error': 'Security restriction: Only global superusers can provision another superuser account.'},
                status=status.HTTP_403_FORBIDDEN
            )

        serializer = UserManagementSerializer(data=request.data)
        if serializer.is_valid():
            user = serializer.save()
            return Response({
                'message': 'User account provisioned successfully.',
                'user': UserManagementSerializer(user).data
            }, status=status.HTTP_201_CREATED)
            
        return Response(serializer.errors, status=status.HTTP_400_BAD_REQUEST)